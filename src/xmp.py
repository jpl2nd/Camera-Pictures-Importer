"""
XMP sidecar file generation.

Writes standard Adobe XMP sidecars (.xmp) that Lightroom reads on import.
Supports: star ratings, color labels, pick/reject flags, keywords, copyright, creator.

XMP spec references:
  - XMP Specification Part 1 (Adobe)
  - Lightroom-specific fields: xmp:Rating, xmp:Label, lr:hierarchicalSubject
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

# Lightroom color label strings (what Lightroom actually writes/reads)
class ColorLabel:
    NONE = ""
    RED = "Red"
    YELLOW = "Yellow"
    GREEN = "Green"
    BLUE = "Blue"
    PURPLE = "Purple"


# Lightroom pick flag values (stored in xmp:Label isn't right — it's a separate field)
# Actually the pick/reject flag is in photomechanic / digiKam namespace.
# Lightroom uses xmp:Rating: -1 = reject, 0 = unflagged, 1-5 = stars
# We encode "reject candidate" as rating=1, "pick" as rating=3+
# so the photographer still has final say.

@dataclass
class XMPData:
    rating: int = 0                    # 0 = unrated, 1-5 stars, -1 = reject
    label: str = ColorLabel.NONE       # Lightroom color label
    keywords: list[str] = field(default_factory=list)
    hierarchical_keywords: list[str] = field(default_factory=list)  # e.g. "Client/SmithWedding"
    creator: str = ""
    copyright: str = ""
    description: str = ""
    capture_date: Optional[datetime] = None
    camera_model: str = ""


def _ns() -> dict[str, str]:
    return {
        "x":    "adobe:ns:meta/",
        "rdf":  "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "xmp":  "http://ns.adobe.com/xap/1.0/",
        "dc":   "http://purl.org/dc/elements/1.1/",
        "lr":   "http://ns.adobe.com/lightroom/1.0/",
        "xmpRights": "http://ns.adobe.com/xap/1.0/rights/",
        "Iptc4xmpCore": "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/",
    }


def generate_xmp(data: XMPData) -> str:
    """
    Build and return an XMP sidecar file as a UTF-8 string.
    """
    ns = _ns()

    # Register all namespaces to avoid ns0/ns1 mangling
    for prefix, uri in ns.items():
        ET.register_namespace(prefix, uri)

    # <?xpacket begin="..." id="W5M0MpCehiHzreSzNTczkc9d"?>
    xpacket_begin = '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
    xpacket_end = '\n<?xpacket end="w"?>'

    # Root: x:xmpmeta
    xmpmeta = ET.Element(f'{{{ns["x"]}}}xmpmeta')
    xmpmeta.set(f'{{{ns["x"]}}}xmptk', "Camera Importer 1.0")

    rdf_root = ET.SubElement(xmpmeta, f'{{{ns["rdf"]}}}RDF')
    desc = ET.SubElement(rdf_root, f'{{{ns["rdf"]}}}Description')
    desc.set(f'{{{ns["rdf"]}}}about', "")

    # --- xmp namespace ---
    if data.rating != 0:
        desc.set(f'{{{ns["xmp"]}}}Rating', str(data.rating))
    if data.label:
        desc.set(f'{{{ns["xmp"]}}}Label', data.label)
    if data.capture_date:
        desc.set(
            f'{{{ns["xmp"]}}}CreateDate',
            data.capture_date.strftime("%Y-%m-%dT%H:%M:%S"),
        )

    # --- dc namespace ---
    if data.creator:
        creator_el = ET.SubElement(desc, f'{{{ns["dc"]}}}creator')
        seq = ET.SubElement(creator_el, f'{{{ns["rdf"]}}}Seq')
        li = ET.SubElement(seq, f'{{{ns["rdf"]}}}li')
        li.text = data.creator

    if data.copyright:
        rights_el = ET.SubElement(desc, f'{{{ns["dc"]}}}rights')
        alt = ET.SubElement(rights_el, f'{{{ns["rdf"]}}}Alt')
        li = ET.SubElement(alt, f'{{{ns["rdf"]}}}li')
        li.set(f'{{{ns["x"]}}}lang', "x-default")
        li.text = data.copyright

    if data.description:
        desc_el = ET.SubElement(desc, f'{{{ns["dc"]}}}description')
        alt = ET.SubElement(desc_el, f'{{{ns["rdf"]}}}Alt')
        li = ET.SubElement(alt, f'{{{ns["rdf"]}}}li')
        li.set(f'{{{ns["x"]}}}lang', "x-default")
        li.text = data.description

    # Flat keywords → dc:subject
    all_keywords = list(data.keywords)
    if all_keywords:
        subject_el = ET.SubElement(desc, f'{{{ns["dc"]}}}subject')
        bag = ET.SubElement(subject_el, f'{{{ns["rdf"]}}}Bag')
        for kw in all_keywords:
            li = ET.SubElement(bag, f'{{{ns["rdf"]}}}li')
            li.text = kw

    # Hierarchical keywords → lr:hierarchicalSubject (Lightroom reads these for keyword tree)
    hier_kws = list(data.hierarchical_keywords)
    if hier_kws:
        hier_el = ET.SubElement(desc, f'{{{ns["lr"]}}}hierarchicalSubject')
        bag = ET.SubElement(hier_el, f'{{{ns["rdf"]}}}Bag')
        for kw in hier_kws:
            li = ET.SubElement(bag, f'{{{ns["rdf"]}}}li')
            li.text = kw

    # Camera info → Iptc4xmpCore:Source (informal, but useful)
    if data.camera_model:
        src = ET.SubElement(desc, f'{{{ns["Iptc4xmpCore"]}}}Source')
        src.text = data.camera_model

    xml_str = ET.tostring(xmpmeta, encoding="unicode", xml_declaration=False)

    return (
        xpacket_begin
        + '<?xml version="1.0" encoding="UTF-8"?>\n'
        + xml_str
        + xpacket_end
    )


def write_sidecar(image_path: Path, data: XMPData) -> Path:
    """
    Write an XMP sidecar file alongside image_path.
    Returns the path of the written .xmp file.
    """
    sidecar_path = image_path.with_suffix(".xmp")
    content = generate_xmp(data)
    sidecar_path.write_text(content, encoding="utf-8")
    return sidecar_path


def build_xmp_from_session(
    capture_date: datetime,
    label: str,
    shoot_type: str,
    photographer_name: str,
    copyright_template: str,
    extra_keywords: list[str],
    camera_model: str,
    rating: int = 0,
    color_label: str = ColorLabel.NONE,
) -> XMPData:
    """
    Construct XMPData from the import session parameters.
    Called once per file (rating/color_label vary per file based on analysis).
    """
    year = capture_date.year

    copyright_str = copyright_template.format(year=year, name=photographer_name)

    # Build keyword list: shoot label + shoot type + any extras
    keywords: list[str] = []
    if label:
        keywords.append(label)
    if shoot_type:
        keywords.append(shoot_type)
    keywords.extend(extra_keywords)

    # Hierarchical: "ShootType|Label" so Lightroom builds a keyword tree
    hierarchical: list[str] = []
    if shoot_type and label:
        hierarchical.append(f"{shoot_type}|{label}")
    elif label:
        hierarchical.append(label)

    return XMPData(
        rating=rating,
        label=color_label,
        keywords=keywords,
        hierarchical_keywords=hierarchical,
        creator=photographer_name,
        copyright=copyright_str,
        capture_date=capture_date,
        camera_model=camera_model,
    )
