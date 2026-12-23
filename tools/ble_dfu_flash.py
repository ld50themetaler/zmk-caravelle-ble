#!/usr/bin/env python3
import argparse
import asyncio
import json
import struct
import sys
import time
import zipfile
import zlib
from pathlib import Path
from bleak import BleakClient, BleakScanner

# Nordic Secure DFU UUIDs
DFU_SERVICE_UUID = "0000fe59-0000-1000-8000-00805f9b34fb"
DFU_CONTROL_POINT_UUID = "8ec90001-f315-4f60-9fb8-838830daea50"
DFU_PACKET_UUID = "8ec90002-f315-4f60-9fb8-838830daea50"

# Opcodes
OP_CREATE = 0x01
OP_SET_PRN = 0x02
OP_CALC_CRC = 0x03
OP_EXECUTE = 0x04
OP_SELECT = 0x06
OP_RESPONSE = 0x60

# Object types
OBJ_COMMAND = 0x01
OBJ_DATA = 0x02

# Result codes
RES_CODES = {
    0x00: "INVALID",
    0x01: "SUCCESS",
    0x02: "OP_CODE_NOT_SUPPORTED",
    0x03: "INVALID_PARAMETER",
    0x04: "INSUFFICIENT_RESOURCES",
    0x05: "INVALID_OBJECT",
    0x07: "UNSUPPORTED_TYPE",
    0x08: "OPERATION_NOT_PERMITTED",
    0x0A: "OPERATION_FAILED",
    0x0B: "EXTENDED_ERROR",
}

EXT_ERROR_CODES = {
    0x00: "NO_ERROR",
    0x01: "INVALID_ERROR_CODE",
    0x02: "WRONG_COMMAND_FORMAT",
    0x03: "UNKNOWN_COMMAND",
    0x04: "INIT_COMMAND_INVALID",
    0x05: "FW_VERSION_FAILURE",
    0x06: "HW_VERSION_FAILURE",
    0x07: "SD_VERSION_FAILURE",
    0x08: "SIGNATURE_MISSING",
    0x09: "WRONG_HASH_TYPE",
    0x0A: "HASH_FAILED",
    0x0B: "WRONG_SIGNATURE_TYPE",
    0x0C: "VERIFICATION_FAILED",
    0x0D: "INSUFFICIENT_SPACE",
}


class DfuController:
    def __init__(self, client: BleakClient):
        self.client = client
        self.response_queue = asyncio.Queue()

    def notification_handler(self, sender, data: bytearray):
        # print(f"  [Notify] {data.hex()}")
        self.response_queue.put_nowait(bytes(data))

    async def send_cmd(self, cmd: bytes, timeout: float = 10.0) -> bytes:
        while not self.response_queue.empty():
            self.response_queue.get_nowait()

        await self.client.write_gatt_char(DFU_CONTROL_POINT_UUID, cmd, response=True)
        resp = await asyncio.wait_for(self.response_queue.get(), timeout=timeout)
        if len(resp) < 3 or resp[0] != OP_RESPONSE:
            raise RuntimeError(f"Invalid response: {resp.hex()}")
        
        req_op = resp[1]
        res_code = resp[2]
        if res_code != 0x01:
            err_str = RES_CODES.get(res_code, f"UNKNOWN_0x{res_code:02X}")
            ext_info = ""
            if res_code == 0x0B and len(resp) >= 4:
                ext_code = resp[3]
                ext_info = f" -> Extended Error: {EXT_ERROR_CODES.get(ext_code, f'0x{ext_code:02X}')}"
            raise RuntimeError(f"DFU Command 0x{req_op:02X} failed: {err_str}{ext_info}")
        return resp

    async def select_object(self, obj_type: int):
        resp = await self.send_cmd(bytes([OP_SELECT, obj_type]))
        max_size, offset, crc = struct.unpack("<III", resp[3:15])
        return max_size, offset, crc

    async def create_object(self, obj_type: int, size: int):
        cmd = bytes([OP_CREATE, obj_type]) + struct.pack("<I", size)
        await self.send_cmd(cmd)

    async def calculate_crc(self):
        resp = await self.send_cmd(bytes([OP_CALC_CRC]))
        offset, crc = struct.unpack("<II", resp[3:11])
        return offset, crc

    async def execute(self):
        await self.send_cmd(bytes([OP_EXECUTE]))

    async def set_prn(self, prn: int = 0):
        cmd = bytes([OP_SET_PRN]) + struct.pack("<H", prn)
        await self.send_cmd(cmd)

    async def write_packet(self, data: bytes):
        await self.client.write_gatt_char(DFU_PACKET_UUID, data, response=False)


async def perform_dfu(
    zip_path: str,
    target_address: str = None,
    packet_delay: float = 0.002,
    prn: int = 0,
    chunk_override: int = 0,
    max_retries: int = 3,
):
    print(f"=== Nordic Secure DFU OTA Tool ===")
    print(f"Package: {zip_path}")
    
    # 1. ZIP パッケージの解析
    with zipfile.ZipFile(zip_path, 'r') as z:
        manifest_data = json.loads(z.read("manifest.json").decode('utf-8'))
        manifest = manifest_data.get("manifest", {})
        app_entry = manifest.get("application", {})
        dat_filename = app_entry.get("dat_file")
        bin_filename = app_entry.get("bin_file")

        if not dat_filename or not bin_filename:
            raise ValueError("manifest.json missing dat_file or bin_file in application")

        init_packet = z.read(dat_filename)
        fw_image = z.read(bin_filename)

    print(f"  Init packet ({dat_filename}): {len(init_packet)} bytes")
    print(f"  Firmware image ({bin_filename}): {len(fw_image)} bytes")

    # 2. デバイスの検出 (見つかるまでループ待機)
    if not target_address:
        print("Scanning for 'DfuTarg' device (press Ctrl+C to cancel)...")
        attempt = 0
        while not target_address:
            attempt += 1
            devices = await BleakScanner.discover(timeout=3.0, return_adv=True)
            for d, adv in devices.values():
                name = adv.local_name or d.name
                if name and "DfuTarg" in name:
                    target_address = d.address
                    print(f"\n  Found DfuTarg at: {target_address} (RSSI: {adv.rssi})")
                    break
            if not target_address:
                sys.stdout.write(f"\r  Waiting for 'DfuTarg'... (scan #{attempt})")
                sys.stdout.flush()

    if not target_address:
        print("Error: Could not find 'DfuTarg'. Please ensure device is in DFU mode.")
        return False

    print(f"Connecting to {target_address}...")
    async with BleakClient(target_address, timeout=15.0) as client:
        print(f"Connected! Initializing DFU controller...")
        dfu = DfuController(client)
        await client.start_notify(DFU_CONTROL_POINT_UUID, dfu.notification_handler)
        await asyncio.sleep(0.5)

        # PRN 設定 (デフォルト 0: ページ単位のCRC検証でフロー制御)
        print(f"Setting Packet Receipt Notification (PRN = {prn})...")
        await dfu.set_prn(prn)

        # MTU サイズからペイロード長を自動決定 (S132 v3.0.0 は通常 23 -> 20B)
        if chunk_override > 0:
            chunk_size = chunk_override
        else:
            try:
                mtu = client.mtu_size or 23
                chunk_size = max(20, mtu - 3)
            except Exception:
                chunk_size = 20
        print(f"  Using chunk_size={chunk_size} bytes, packet_delay={packet_delay}s")

        # ----------------------------------------------------
        # Step 1: Init Packet (Command Object) 送信
        # ----------------------------------------------------
        print("\n--- [1/2] Sending Init Packet ---")
        max_cmd_size, offset, crc = await dfu.select_object(OBJ_COMMAND)
        print(f"  Command Object status: max_size={max_cmd_size}, offset={offset}, crc=0x{crc:08X}")

        print(f"  Creating Command Object (size={len(init_packet)})...")
        await dfu.create_object(OBJ_COMMAND, len(init_packet))

        for i in range(0, len(init_packet), chunk_size):
            chunk = init_packet[i : i + chunk_size]
            await dfu.write_packet(chunk)
            if packet_delay > 0:
                await asyncio.sleep(packet_delay)

        offset, crc = await dfu.calculate_crc()
        local_crc = zlib.crc32(init_packet) & 0xFFFFFFFF
        print(f"  CRC check: Remote=0x{crc:08X}, Local=0x{local_crc:08X} (offset={offset})")
        if crc != local_crc or offset != len(init_packet):
            raise RuntimeError("Init packet CRC mismatch!")

        print("  Executing Init Packet (Signature & SD validation)...")
        await dfu.execute()
        print("  Init Packet ACCEPTED by bootloader!")

        # ----------------------------------------------------
        # Step 2: Firmware Image (Data Object) 送信
        # ----------------------------------------------------
        print("\n--- [2/2] Sending Firmware Image ---")
        max_data_size, offset, crc = await dfu.select_object(OBJ_DATA)
        print(f"  Data Object status: page_size={max_data_size}, offset={offset}, crc=0x{crc:08X}")

        total_size = len(fw_image)
        bytes_sent = 0
        current_delay = packet_delay
        t_start = time.monotonic()

        # max_data_size (通常4096バイト) ごとにページ分割して送信＋CRC検証＋リトライ
        while bytes_sent < total_size:
            page_chunk = fw_image[bytes_sent : bytes_sent + max_data_size]
            page_len = len(page_chunk)
            expected_offset = bytes_sent + page_len
            local_crc = zlib.crc32(fw_image[:expected_offset]) & 0xFFFFFFFF

            page_ok = False
            for attempt in range(1, max_retries + 1):
                await dfu.create_object(OBJ_DATA, page_len)

                for j in range(0, page_len, chunk_size):
                    pkt = page_chunk[j : j + chunk_size]
                    await dfu.write_packet(pkt)
                    if current_delay > 0:
                        await asyncio.sleep(current_delay)

                remote_offset, remote_crc = await dfu.calculate_crc()
                if remote_offset == expected_offset and remote_crc == local_crc:
                    page_ok = True
                    break

                # パケット落ち等でCRC不一致の場合は少しだけウェイトを入れて再送
                print(
                    f"\n  [WARN] Page CRC mismatch at offset {bytes_sent} "
                    f"(attempt {attempt}/{max_retries}: "
                    f"remote={remote_offset}/0x{remote_crc:08X}, "
                    f"local={expected_offset}/0x{local_crc:08X}). Retrying..."
                )
                current_delay = max(current_delay + 0.001, 0.001)
                await asyncio.sleep(0.05)

            if not page_ok:
                raise RuntimeError(
                    f"Failed to transfer page at offset {bytes_sent} after {max_retries} attempts"
                )

            bytes_sent = expected_offset
            elapsed = time.monotonic() - t_start
            speed = (bytes_sent / 1024.0) / elapsed if elapsed > 0 else 0.0
            percent = (bytes_sent / total_size) * 100
            sys.stdout.write(
                f"\r  Progress: {bytes_sent}/{total_size} bytes ({percent:.1f}%) "
                f"- {speed:.1f} KB/s - CRC: OK   "
            )
            sys.stdout.flush()

            await dfu.execute()

        elapsed_total = time.monotonic() - t_start
        avg_speed = (total_size / 1024.0) / elapsed_total if elapsed_total > 0 else 0.0
        print(
            f"\n\nAll firmware data sent and verified successfully in "
            f"{elapsed_total:.1f}s ({avg_speed:.1f} KB/s)!"
        )

    print("Waiting for device reboot and flash copy/validation (6s)...")
    await asyncio.sleep(6.0)

    print("Verifying device exited DFU mode...")
    devices = await BleakScanner.discover(timeout=4.0, return_adv=True)
    still_dfu = False
    app_seen = False
    for d, adv in devices.values():
        name = adv.local_name or d.name or ""
        if d.address.upper() == target_address.upper() and "DfuTarg" in name:
            still_dfu = True
        if "Caravelle" in name:
            app_seen = True

    if still_dfu:
        print(
            f"  [WARN] {target_address} is STILL advertising as 'DfuTarg' after reboot.\n"
            "  The firmware may have fallen back to DFU (e.g., low battery or copy incomplete).\n"
            "  Try power-cycling the board, or replacing batteries and retrying OTA."
        )
        return False

    if app_seen:
        print("  Verified: 'Caravelle' is advertising!")
    else:
        print(
            "  Verified: 'DfuTarg' is no longer advertising "
            "(right peripheral connects silently to left central)."
        )
    print("=== OTA Update Completed Successfully! ===")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Nordic Secure DFU OTA Flasher (fast mode with page CRC retry)"
    )
    parser.add_argument("zip_file", help="Path to OTA ZIP package")
    parser.add_argument("address", nargs="?", default=None, help="Optional BLE address")
    parser.add_argument(
        "--delay",
        type=float,
        default=0.002,
        help="Per-packet sleep in seconds (default: 0.002, auto-increases on CRC retry)",
    )
    parser.add_argument(
        "--prn",
        type=int,
        default=0,
        help="Packet Receipt Notification interval (default: 0)",
    )
    parser.add_argument(
        "--chunk",
        type=int,
        default=0,
        help="Override chunk size in bytes (default: 0 = auto from MTU)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Max retries per 4KB page on CRC mismatch (default: 3)",
    )
    args = parser.parse_args()

    success = asyncio.run(
        perform_dfu(
            args.zip_file,
            args.address,
            packet_delay=args.delay,
            prn=args.prn,
            chunk_override=args.chunk,
            max_retries=args.retries,
        )
    )
    sys.exit(0 if success else 1)
