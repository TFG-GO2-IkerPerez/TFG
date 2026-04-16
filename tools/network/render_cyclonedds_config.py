from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path

CYCLONEDDS_NAMESPACE = "https://cdds.io/config"
DEFAULT_TEMPLATE_PATH = Path(__file__).with_name("cyclonedds.wifi.template.xml")
VALID_INTERFACE_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]+$")


def validate_interface_name(interface_name: str) -> str:
    if not VALID_INTERFACE_PATTERN.fullmatch(interface_name):
        raise ValueError(
            "Interface name must use only letters, numbers, dot, underscore, colon, or hyphen."
        )
    return interface_name


def render_config(
    *, interface_name: str, template_path: Path = DEFAULT_TEMPLATE_PATH
) -> str:
    validate_interface_name(interface_name)
    ET.register_namespace("", CYCLONEDDS_NAMESPACE)

    tree = ET.parse(template_path)
    network_interface = tree.find(".//{https://cdds.io/config}NetworkInterface")
    if network_interface is None:
        raise ValueError(
            "Template does not contain a CycloneDDS NetworkInterface node."
        )

    network_interface.set("name", interface_name)
    rendered = ET.tostring(tree.getroot(), encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + rendered + "\n"


def write_config(
    *,
    interface_name: str,
    output_path: Path,
    template_path: Path = DEFAULT_TEMPLATE_PATH,
    overwrite: bool = False,
) -> Path:
    resolved_output_path = output_path.expanduser().resolve()
    if resolved_output_path.exists() and not overwrite:
        raise FileExistsError(
            f"Refusing to overwrite existing file: {resolved_output_path}"
        )

    rendered = render_config(
        interface_name=interface_name,
        template_path=template_path,
    )
    resolved_output_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_output_path.write_text(rendered, encoding="utf-8")
    return resolved_output_path


def build_cyclonedds_uri(config_path: Path) -> str:
    return config_path.expanduser().resolve().as_uri()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render a CycloneDDS configuration pinned to a specific network interface."
    )
    parser.add_argument(
        "--interface",
        required=True,
        help="Network interface name to pin in the generated CycloneDDS config.",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="Destination path for the generated cyclonedds.xml file.",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=DEFAULT_TEMPLATE_PATH,
        help="Template XML path. Defaults to tools/network/cyclonedds.wifi.template.xml.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing an existing output file.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_path = write_config(
        interface_name=args.interface,
        output_path=args.output,
        template_path=args.template,
        overwrite=args.overwrite,
    )
    print(f"Wrote CycloneDDS config: {output_path}")
    print(f'Export with: export CYCLONEDDS_URI="{build_cyclonedds_uri(output_path)}"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
