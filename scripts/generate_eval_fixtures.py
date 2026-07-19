from __future__ import annotations

from pathlib import Path

import pymupdf

FIXTURES = {
    "electrical_safety.pdf": [
        ("Lockout and tagout", "Before electrical maintenance, identify every energy source, notify affected staff, shut down equipment, isolate each source, apply personal locks and tags, release stored energy, and verify zero energy with a rated tester. The person who installs a personal lock normally removes it."),
        ("Personal protective equipment", "Voltage-rated insulating gloves must be electrically tested every six months and inspected before each use. Arc-flash work requires PPE selected from the incident-energy assessment, including face protection and flame-resistant clothing."),
        ("Protective grounding", "The target resistance for the facility protective grounding electrode is 5 ohms or less. Measure and record grounding resistance annually and after any grounding-system alteration."),
        ("Electrical emergency response", "For electrical shock, disconnect the energy source without touching the casualty directly. Call emergency services, begin CPR if trained and required, secure the area, and report the incident before equipment is returned to service."),
        ("Inspection schedule", "Operators perform a monthly visual inspection for damaged cables, loose covers, overheating, and unreadable labels. A qualified technician performs thermographic inspection annually while equipment is under representative load."),
    ],
    "network_operations.pdf": [
        ("VLAN trunk standard", "Infrastructure trunk ports use IEEE 802.1Q. Native VLAN 99 is reserved for untagged management traffic and must not carry user endpoints. Allowed VLAN lists must be explicitly configured at both ends."),
        ("OSPF baseline", "All internal OSPF adjacencies connect to backbone area 0. Ethernet interfaces use a 10-second hello interval and a 40-second dead interval unless an approved design states otherwise."),
        ("Configuration backups", "Network device configurations are backed up every day at 02:00 local time. Successful backups are retained for 30 days, encrypted at rest, and tested by restoring one selected configuration each month."),
        ("Priority-one incidents", "A P1 network incident must be acknowledged within 15 minutes. The incident lead sends stakeholder updates every 30 minutes until service is restored or the incident is downgraded."),
        ("Management services", "Managed network equipment uses SNMPv3 in authPriv mode. Devices synchronize time with the two approved internal NTP servers; consistent time is required for useful event correlation."),
    ],
    "cooling_systems.pdf": [
        ("Chilled-water temperatures", "The nominal chilled-water supply temperature is 7 degrees Celsius and the nominal return temperature is 12 degrees Celsius. Operators investigate a sustained delta below 3 degrees Celsius."),
        ("Pump operation", "Maintain 250 kilopascals differential pressure at the index circuit. Duty and standby pumps alternate automatically every week so both pumps receive regular operating time."),
        ("Air filters", "Inspect air filters monthly. Replace a filter when its measured pressure drop reaches 150 pascals or when it is visibly damaged, whichever occurs first."),
        ("Temperature alarms", "The equipment-room high-temperature alert activates at 30 degrees Celsius. At 35 degrees Celsius the protective shutdown sequence starts to prevent equipment damage."),
        ("Preventive maintenance", "Inspect and clean heat-exchanger tubes quarterly. Check refrigerant charge and perform a leak inspection every six months, recording results in the maintenance log."),
    ],
}


def build_pdf(path: Path, pages: list[tuple[str, str]]) -> None:
    document = pymupdf.open()
    for page_number, (title, body) in enumerate(pages, start=1):
        page = document.new_page(width=595, height=842)
        page.insert_text((58, 62), "Technical Operations Manual", fontsize=10, color=(0.2, 0.35, 0.28))
        page.insert_text((58, 105), title, fontsize=20)
        page.insert_textbox((58, 145, 535, 700), body, fontsize=12, lineheight=1.45)
        page.insert_text((58, 798), f"Physical page {page_number}", fontsize=9, color=(0.4, 0.4, 0.4))
    document.set_metadata({"title": path.stem.replace("_", " ").title(), "author": "Local RAG Assistant"})
    document.save(path)
    document.close()


def main() -> None:
    output = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
    output.mkdir(parents=True, exist_ok=True)
    for filename, pages in FIXTURES.items():
        build_pdf(output / filename, pages)
        print(f"generated {output / filename}")


if __name__ == "__main__":
    main()

