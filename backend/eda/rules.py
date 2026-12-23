import re


def matches(text):
    compact = re.sub(r"\s+", "", text.upper()).replace("×", "X").replace("*", "X").replace("²", "2")
    return all(
        k in compact
        for k in (
            "32X8",
            "0402",
            "红色",
            "256颗",
            "两颗HT16K33A",
            "5V",
            "CH32V203C8T6",
            "12MHZ",
            "USB-C",
            "0.75A",
            "ME6211",
            "3V3",
            "LSM6DS3TR-C",
            "SPI",
            "RESET",
            "BOOT",
            "MODE",
            "1X4",
            "SWD",
            "四层",
            "96.5X49.5",
            "IN1GND",
            "IN25V",
            "上拉接5V",
            "各走一路I2C",
            "L1信号",
            "L4信号",
        )
    )
