"""Generate Skyline .sky.view DockPanel layouts with chromatogram graphs arranged tiled."""
import math
from pathlib import Path
from urllib.parse import quote
import xml.etree.ElementTree as ET

MAX_TILED_GRAPHS = 100
GRAPH_PREFIX = "pwiz.Skyline.Controls.Graphs.GraphChromatogram|"


def _proportion(value):
    return f"{value:.15g}"


def _encode_replicate(name):
    return quote(name, safe="-_.~")


def _replicates_and_tree(sky_path):
    root = ET.parse(sky_path).getroot()
    replicates = [
        rep.attrib["name"]
        for rep in root.findall("./settings_summary/measured_results/replicate")
        if rep.get("name")
    ][:MAX_TILED_GRAPHS]
    groups = [child for child in root if child.tag in ("peptide_list", "molecule_list")]
    first_target = (
        next((child for child in groups[0] if child.tag in ("peptide", "molecule")), None)
        if groups else None
    )
    if first_target is not None:
        precursors = first_target.findall("precursor")
        nested = f"0({','.join(str(i) for i in range(len(precursors)))})" if precursors else "0"
        tree = f"pwiz.Skyline.Controls.SequenceTreeForm|0({nested})|1,1|0|FilesTreeShownOnce"
    else:
        tree = "pwiz.Skyline.Controls.SequenceTreeForm"
    return replicates, tree


def view_path_for(sky_path):
    path = Path(sky_path)
    return path.with_name(path.name + ".view")


def is_tiled_view(view_path, replicates):
    if not replicates or not view_path.is_file():
        return False
    try:
        root = ET.parse(view_path).getroot()
    except (OSError, ET.ParseError):
        return False
    expected = {GRAPH_PREFIX + _encode_replicate(name) for name in replicates}
    chrom_ids = {
        content.get("ID")
        for content in root.findall("./Contents/Content")
        if content.get("PersistString") in expected
        and content.get("IsHidden") == "False"
        and content.get("IsFloating") == "False"
    }
    if len(chrom_ids) != len(expected):
        return False
    nested_refs = {
        pane.get("RefID")
        for pane in root.findall("./DockZones/DockZone[@DockState='Document']/NestedPanes/Pane")
    }
    tiled_chroms = set()
    for pane in root.findall("./Panes/Pane[@DockState='Document']"):
        if pane.get("ID") not in nested_refs:
            continue
        refs = [c.get("RefID") for c in pane.findall("./Contents/Content") if c.get("RefID") in chrom_ids]
        if len(refs) != 1:
            return False
        tiled_chroms.update(refs)
    return tiled_chroms == chrom_ids


def tiled_view_xml(sky_path):
    replicates, tree_persist = _replicates_and_tree(sky_path)
    if not replicates:
        return None
    n = len(replicates)
    rows = max(1, math.isqrt(n))
    grid = []
    index = 0
    for r in range(rows):
        count = math.ceil((n - index) / (rows - r))
        grid.append(list(range(index, index + count)))
        index += count

    panel = ET.Element(
        "DockPanel",
        FormatVersion="1.0",
        DockLeftPortion="0.25",
        DockRightPortion="0.25",
        DockTopPortion="0.25",
        DockBottomPortion="0.25",
        ActiveDocumentPane="1",
        ActivePane="0",
    )
    contents = ET.SubElement(panel, "Contents", Count=str(2 + n))
    ET.SubElement(contents, "Content", ID="0", PersistString=tree_persist,
                  AutoHidePortion="0.25", IsHidden="False", IsFloating="False")
    ET.SubElement(contents, "Content", ID="1",
                  PersistString="pwiz.Skyline.Controls.FilesTree.FilesTreeForm|0|-1,|0",
                  AutoHidePortion="0.25", IsHidden="False", IsFloating="False")
    for i, name in enumerate(replicates, 2):
        ET.SubElement(contents, "Content", ID=str(i),
                      PersistString=GRAPH_PREFIX + _encode_replicate(name),
                      AutoHidePortion="0.25", IsHidden="False", IsFloating="False")

    panes = ET.SubElement(panel, "Panes", Count=str(1 + n))
    left_pane = ET.SubElement(panes, "Pane", ID="0", DockState="DockLeft", ActiveContent="0")
    left_contents = ET.SubElement(left_pane, "Contents", Count="2")
    ET.SubElement(left_contents, "Content", ID="0", RefID="0")
    ET.SubElement(left_contents, "Content", ID="1", RefID="1")

    zones = ET.SubElement(panel, "DockZones")
    doc_zone = ET.SubElement(zones, "DockZone", ID="0", DockState="Document", ZOrderIndex="1")
    nested_doc = ET.SubElement(doc_zone, "NestedPanes", Count=str(n))

    next_pane_id = 1
    next_nested_id = 0
    row_lead_pane = {}

    def add_doc_pane(content_id, prev_pane, alignment, proportion):
        nonlocal next_pane_id, next_nested_id
        pane_id = next_pane_id
        next_pane_id += 1
        pane = ET.SubElement(panes, "Pane", ID=str(pane_id), DockState="Document",
                             ActiveContent=str(content_id))
        pane_contents = ET.SubElement(pane, "Contents", Count="1")
        ET.SubElement(pane_contents, "Content", ID="0", RefID=str(content_id))
        ET.SubElement(nested_doc, "Pane", ID=str(next_nested_id), RefID=str(pane_id),
                      PrevPane=str(prev_pane), Alignment=alignment,
                      Proportion=_proportion(proportion))
        next_nested_id += 1
        return pane_id

    for r, row in enumerate(grid):
        content_id = 2 + row[0]
        if r == 0:
            row_lead_pane[r] = add_doc_pane(content_id, -1, "Right", 0.5)
        else:
            row_lead_pane[r] = add_doc_pane(content_id, row_lead_pane[r - 1], "Bottom",
                                            (rows - r) / (rows - r + 1))

    for r, row in enumerate(grid):
        cols = len(row)
        prev = row_lead_pane[r]
        for c in range(1, cols):
            prev = add_doc_pane(2 + row[c], prev, "Right", (cols - c) / (cols - c + 1))

    left_zone = ET.SubElement(zones, "DockZone", ID="1", DockState="DockLeft", ZOrderIndex="2")
    left_nested = ET.SubElement(left_zone, "NestedPanes", Count="1")
    ET.SubElement(left_nested, "Pane", ID="0", RefID="0", PrevPane="-1", Alignment="Bottom", Proportion="0.5")
    for zone_id, state in enumerate(("DockRight", "DockTop", "DockBottom"), 2):
        zone = ET.SubElement(zones, "DockZone", ID=str(zone_id), DockState=state, ZOrderIndex=str(zone_id + 1))
        ET.SubElement(zone, "NestedPanes", Count="0")
    ET.SubElement(panel, "FloatingWindows", Count="0")

    ET.indent(panel, space="  ")
    body = ET.tostring(panel, encoding="unicode")
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!--DigitalRune Docking Windows configuration file.-->\n"
        "<!--!!! AUTOMATICALLY GENERATED CONTENT. DO NOT MODIFY !!!-->\n"
        f"{body}\n"
    )


def ensure_tiled_view(sky_path):
    path = Path(sky_path)
    if not path.is_file():
        return None
    replicates, _ = _replicates_and_tree(path)
    if not replicates:
        return None
    view_path = view_path_for(path)
    if is_tiled_view(view_path, replicates):
        return view_path
    xml_text = tiled_view_xml(path)
    if xml_text is not None:
        view_path.write_text(xml_text, encoding="utf-8")
    return view_path
