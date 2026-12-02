"""Build the two freestanding example firmware images using Arm GNU Toolchain."""

import argparse
from pathlib import Path
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="arm-none-eabi-gcc", help="compiler name or full path")
    args = parser.parse_args()
    compiler = shutil.which(args.cc)
    if compiler is None:
        parser.error("Arm GNU Toolchain compiler was not found. Add it to PATH or use --cc.")

    source = Path(__file__).resolve().parent
    out = source.parents[1] / "build"
    out.mkdir(exist_ok=True)
    flags = [
        "-std=gnu11", "-mcpu=cortex-m3", "-mthumb", "-Os",
        "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-nostdlib",
        "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
        "-ffunction-sections", "-fdata-sections",
        "-Wl,--gc-sections,--build-id=none", "-T", str(source / "demo.ld"),
    ]
    for variant, duty, reply in (("a", 25, "0xA1"), ("b", 75, "0xB2")):
        image = out / f"demo-{variant}.elf"
        try:
            subprocess.run(
                [compiler, *flags, f"-DDEMO_DUTY={duty}", f"-DDEMO_REPLY={reply}",
                 str(source / "demo.c"), "-o", str(image)],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            parser.exit(1, f"Failed to build {image.name}: {error}\n")
        print(image)


if __name__ == "__main__":
    main()
