"""DAVID list preparation and SOAP contract regression tests.

All fixtures and outputs live in a temporary directory.  No real DAVID
account or network access is needed for these tests.
"""

from __future__ import annotations

import csv
import hashlib
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from app import david_analysis
from app.enrichment import read_david
from app.proteomics import PipelineError


def _checksum(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def _manifest(path: Path, values: dict[str, str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows(values.items())


def _soap_reply(method: str, returns: list[str]) -> bytes:
    body = "".join(f"<return>{item}</return>" for item in returns)
    return (
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        f"<soap:Body><{method}Response>{body}</{method}Response></soap:Body>"
        "</soap:Envelope>"
    ).encode("utf-8")


def _chart_record(category: str, term: str) -> str:
    fields = {
        "categoryName": category,
        "termName": term,
        "listHits": "3",
        "listTotals": "12",
        "popHits": "5",
        "popTotals": "100",
        "ease": "0.002",
        "benjamini": "0.04",
        "foldEnrichment": "5.0",
        "fisher": "0.001",
        "afdr": "0.4",
        "bonferroni": "0.06",
        "geneIds": "tp53,sod1",
    }
    return "".join(f"<{key}>{value}</{key}>" for key, value in fields.items())


class _Response:
    def __init__(self, raw: bytes) -> None:
        self.raw = raw

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.raw


class _Opener:
    def __init__(self, replies: list[bytes]) -> None:
        self.replies = iter(replies)
        self.requests: list[object] = []

    def open(self, request: object, timeout: float) -> _Response:
        self.requests.append(request)
        return _Response(next(self.replies))


class DavidAnalysisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="proms-david-analysis-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runs = self.root / "runs"

    def _protein_source(self) -> tuple[Path, Path]:
        source = self.root / "protein-source"
        source.mkdir()
        workbook = source / "pro_DE.xlsx"
        book = Workbook()
        all_sheet = book.active
        all_sheet.title = "All"
        all_sheet.append(("Gene name", "FC"))
        up = book.create_sheet("Up")
        up.append(("Gene name", "FC"))
        for gene in ("tp53", "TP53", " NA ", "a;b", "abc def", "sod1"):
            up.append((gene, 2))
        down = book.create_sheet("Down")
        down.append(("Gene name", "FC"))
        down.append(("mapk1", 0.5))
        book.save(workbook)
        (source / "pro_centered.xlsx").write_bytes(b"placeholder")
        (source / "volcano_input.csv").write_text("placeholder", encoding="utf-8")
        _manifest(source / "run_info.tsv", {
            "status": "complete", "stage": "preprocess",
            "pro_DE_md5": _checksum(workbook),
        })
        return source, workbook

    def _acetyl_source(self) -> tuple[Path, Path]:
        source = self.root / "acetyl-source"
        source.mkdir()
        workbook = source / "ace_pro_merged.xlsx"
        book = Workbook()
        book.active.title = "All_Filtered"
        for name, gene in (
            ("Up (FC>=1.5 & P<0.05)", "stat3"),
            ("Down (FC<=0.667 & P<0.05)", "akt1"),
        ):
            sheet = book.create_sheet(name)
            sheet.append(("Site", "Gene name"))
            sheet.append(("K10", gene))
        book.save(workbook)
        data_csv = source / "acetyl_results.csv"
        data_csv.write_text("Gene name\nstat3\nakt1\n", encoding="utf-8")
        _manifest(source / "run_info.tsv", {
            "status": "complete", "stage": "acetyl", "module": "acetylation",
            "workbook_md5": _checksum(workbook), "csv_md5": _checksum(data_csv),
        })
        return source, workbook

    def test_protein_prepare_only_audits_rows_and_preserves_source(self) -> None:
        source, workbook = self._protein_source()
        original = workbook.read_bytes()
        with patch.object(david_analysis, "RUNS_DIR", self.runs):
            result = david_analysis.run_david_analysis(
                source, "protein", "up", "Danio rerio", "", prepare_only=True,
            )
        self.assertEqual(workbook.read_bytes(), original)
        self.assertEqual(result.metrics["status"], "complete")
        self.assertEqual(result.metrics["stage"], "david-list-prepared")
        self.assertEqual(result.metrics["submitted_genes"], "2")
        self.assertEqual(result.metrics["duplicate_rows"], "1")
        self.assertEqual(result.metrics["missing_rows"], "1")
        self.assertEqual(result.metrics["ambiguous_rows"], "2")
        with result.files["基因列表 CSV"].open(encoding="utf-8-sig", newline="") as handle:
            self.assertEqual(
                [row["gene_symbol"] for row in csv.DictReader(handle)],
                ["tp53", "sod1"],
            )
        self.assertEqual(sorted(path.name for path in result.run_dir.iterdir()), [
            "david-timing.log", "gene_audit.csv", "gene_list.csv", "module.json", "run_info.tsv",
        ])

    def test_acetyl_uses_selected_direction_and_rejects_modified_source(self) -> None:
        source, workbook = self._acetyl_source()
        selected = david_analysis.extract_gene_selection(source, "acetyl", "down")
        self.assertEqual(selected.genes, ("akt1",))
        self.assertEqual(selected.sheet, "Down (FC<=0.667 & P<0.05)")
        workbook.write_bytes(workbook.read_bytes() + b"modified")
        with self.assertRaisesRegex(PipelineError, "发生变化"):
            david_analysis.extract_gene_selection(source, "acetyl", "up")

    def test_protein_rejects_modified_workbook_even_if_manifest_complete(self) -> None:
        source, workbook = self._protein_source()
        workbook.write_bytes(workbook.read_bytes() + b"modified")
        with self.assertRaisesRegex(PipelineError, "发生变化"):
            david_analysis.extract_gene_selection(source, "protein", "up")

    def test_species_selection_uses_list_position_instead_of_taxonomy_id(self) -> None:
        candidates = david_analysis._species_candidates(
            "Danio rerio(2), Homo sapiens(155), Mus musculus(9)"
        )
        self.assertEqual(david_analysis._species_index("Homo sapiens", candidates), 1)
        self.assertEqual(david_analysis._species_choice("9606"), ("Homo sapiens", "9606"))
        with self.assertRaisesRegex(PipelineError, "候选物种"):
            david_analysis._species_index("Rattus norvegicus", candidates)

    def test_soap_client_encodes_method_arguments_and_reuses_opener(self) -> None:
        client = david_analysis.DavidSOAPClient()
        opener = _Opener([
            _soap_reply("authenticate", ["true"]),
            _soap_reply("addList", ["0.75"]),
        ])
        client.opener = opener
        auth, _ = client.call("authenticate", "person@example.org")
        added, _ = client.call("addList", "tp53,sod1", "OFFICIAL_GENE_SYMBOL", "test", 0)
        self.assertEqual(david_analysis._return_text(auth), "true")
        self.assertEqual(david_analysis._return_text(added), "0.75")
        self.assertEqual(len(opener.requests), 2)
        first = opener.requests[0]
        self.assertEqual(first.full_url, david_analysis.SOAP_ENDPOINT)
        envelope = ET.fromstring(first.data)
        self.assertEqual(envelope.tag, f"{{{david_analysis.SOAP_NS}}}Envelope")
        body = next(node for node in envelope if david_analysis._local(node) == "Body")
        operation = next(iter(body))
        self.assertEqual(david_analysis._local(operation), "authenticate")
        self.assertEqual(operation[0].text, "person@example.org")
        second = ET.fromstring(opener.requests[1].data)
        operation = next(iter(next(iter(second))))
        self.assertEqual(david_analysis._local(operation), "addList")
        self.assertEqual([child.text for child in operation], [
            "tp53,sod1", "OFFICIAL_GENE_SYMBOL", "test", "0",
        ])

    def test_online_mock_splits_go_kegg_and_does_not_store_email(self) -> None:
        source, _ = self._protein_source()
        email = "private@example.org"
        chart = _soap_reply("getChartReport", [
            _chart_record("GOTERM_BP_DIRECT", "GO:0000001~test process"),
            _chart_record("KEGG_PATHWAY", "dre03430:Mismatch repair"),
        ])
        calls: list[tuple[str, tuple[object, ...]]] = []

        class FakeClient:
            def call(self, method: str, *args: object) -> tuple[ET.Element, bytes]:
                calls.append((method, args))
                replies = {
                    "authenticate": _soap_reply(method, ["true"]),
                    "getConversionTypes": _soap_reply(method, ["OFFICIAL_GENE_SYMBOL"]),
                    "addList": _soap_reply(method, ["0.75"]),
                    "getSpecies": _soap_reply(method, ["Danio rerio(2), Homo sapiens(1)"]),
                    "setCurrentSpecies": _soap_reply(method, ["0"]),
                    "getCurrentSpecies": _soap_reply(method, ["0"]),
                    "getAllPopulationNames": _soap_reply(method,["Danio rerio"]),
                    "getCurrentPopulation": _soap_reply(method,["0"]),
                    "setCategories": _soap_reply(method, [",".join(david_analysis.CATEGORIES)]),
                    "getChartReport": chart,
                }
                raw = replies[method]
                return ET.fromstring(raw), raw

        with patch.object(david_analysis, "RUNS_DIR", self.runs), patch.object(
            david_analysis, "DavidSOAPClient", FakeClient,
        ):
            result = david_analysis.run_david_analysis(
                source, "protein", "up", "Danio rerio", email,
            )
        self.assertEqual(result.metrics["status"], "complete")
        self.assertEqual(result.metrics["go_terms"], "1")
        self.assertEqual(result.metrics["kegg_terms"], "1")
        self.assertEqual(result.metrics["david_species_index"], "0")
        self.assertEqual(result.metrics["david_mapping_fraction"], "0.75")
        self.assertEqual([name for name, _ in calls], [
            "authenticate", "getConversionTypes", "addList", "getSpecies", "setCurrentSpecies",
            "getCurrentSpecies", "getAllPopulationNames", "getCurrentPopulation", "setCategories", "getChartReport",
        ])
        self.assertEqual(next(args for name, args in calls if name == "setCurrentSpecies"), ("0",))
        with result.files["GO Chart"].open(encoding="utf-8-sig", newline="") as handle:
            go_rows = list(csv.DictReader(handle))
        with result.files["KEGG Chart"].open(encoding="utf-8-sig", newline="") as handle:
            kegg_rows = list(csv.DictReader(handle))
        self.assertEqual(go_rows[0]["Term"], "GO:0000001~test process")
        self.assertEqual(kegg_rows[0]["Term"], "dre03430:Mismatch repair")
        self.assertEqual(go_rows[0]["P-Value"], "0.002")
        self.assertEqual(go_rows[0]["Fisher Exact"], "0.001")
        self.assertEqual(go_rows[0]["FDR"], "0.004")
        self.assertEqual(kegg_rows[0]["FDR"], "0.004")
        self.assertEqual(go_rows[0]["Benjamini"], "0.04")
        self.assertEqual(go_rows[0]["Bonferroni"], "0.06")
        self.assertEqual(result.metrics["fdr_source_unit"], "percent")
        self.assertEqual(result.metrics["fdr_output_unit"], "probability_0_1")
        self.assertEqual((result.run_dir / "david_chart_response.xml").read_bytes(), chart)
        imported_go, _ = read_david(
            result.files["GO Chart"], "go", dataset="蛋白组", direction="Up",
            species="Danio rerio", background="DAVID 默认背景",
        )
        imported_kegg, _ = read_david(
            result.files["KEGG Chart"], "kegg", dataset="蛋白组", direction="Up",
            species="Danio rerio", background="DAVID 默认背景",
        )
        self.assertEqual(imported_go[0]["term_id"], "GO:0000001")
        self.assertEqual(imported_kegg[0]["term_id"], "dre03430")
        for output in result.run_dir.iterdir():
            self.assertNotIn(email.encode(), output.read_bytes(), output.name)

    def test_fdr_percentages_include_values_below_one_and_endpoints(self) -> None:
        raw = _soap_reply("getChartReport", [
            _chart_record("GOTERM_BP_DIRECT", "GO:0000001~test process")
        ])
        base = david_analysis._chart_records(ET.fromstring(raw))[0]
        for value, expected in (("0", 0.0), ("0.4", 0.004), ("1", 0.01), ("100", 1.0)):
            with self.subTest(value=value):
                _, row = david_analysis._chart_row({**base, "afdr": value}, 1)
                self.assertEqual(float(row["FDR"]), expected)

    def test_fdr_missing_optional_field_and_legacy_field(self) -> None:
        raw = _soap_reply("getChartReport", [
            _chart_record("GOTERM_BP_DIRECT", "GO:0000001~test process")
        ])
        base = david_analysis._chart_records(ET.fromstring(raw))[0]
        base.pop("afdr")
        for optional in ({}, {"afdr": ""}, {"afdr": "  "}):
            _, row = david_analysis._chart_row({**base, **optional}, 1)
            self.assertEqual(row["FDR"], "")
        _, row = david_analysis._chart_row({**base, "fdr": "3.2"}, 1)
        self.assertEqual(float(row["FDR"]), 0.032)
        _, row = david_analysis._chart_row({**base, "afdr": "0.4", "fdr": "3.2"}, 1)
        self.assertEqual(float(row["FDR"]), 0.004)

    def test_fdr_rejects_invalid_or_nonfinite_percentages(self) -> None:
        raw = _soap_reply("getChartReport", [
            _chart_record("GOTERM_BP_DIRECT", "GO:0000001~test process")
        ])
        base = david_analysis._chart_records(ET.fromstring(raw))[0]
        for value in ("-1", "100.1", "NaN", "inf", "-inf", "not-a-number"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(PipelineError, "FDR"):
                    david_analysis._chart_row({**base, "afdr": value}, 1)

    def test_cancel_during_empty_chart_does_not_mark_run_complete(self) -> None:
        source, _ = self._protein_source()
        cancel = threading.Event()

        class FakeClient:
            def call(self, method: str, *_args: object) -> tuple[ET.Element, bytes]:
                replies = {
                    "authenticate": "true",
                    "getConversionTypes": "OFFICIAL_GENE_SYMBOL",
                    "addList": "0.75",
                    "getSpecies": "Danio rerio(2)",
                    "setCurrentSpecies": "0",
                    "getCurrentSpecies": "0",
                    "getAllPopulationNames": "Danio rerio",
                    "getCurrentPopulation": "0",
                    "setCategories": ",".join(david_analysis.CATEGORIES),
                    "getChartReport": "",
                }
                raw = _soap_reply(method, [replies[method]] if replies[method] else [])
                if method == "getChartReport":
                    cancel.set()
                return ET.fromstring(raw), raw

        with patch.object(david_analysis, "RUNS_DIR", self.runs), patch.object(
            david_analysis, "DavidSOAPClient", FakeClient,
        ):
            with self.assertRaisesRegex(PipelineError, "已取消"):
                david_analysis.run_david_analysis(
                    source, "protein", "up", "Danio rerio", "private@example.org",
                    cancel_event=cancel,
                )
        run_dir = next(self.runs.rglob('run_info.tsv')).parent
        with (run_dir / "run_info.tsv").open(encoding="utf-8-sig", newline="") as handle:
            manifest = dict(csv.reader(handle, delimiter="\t"))
        self.assertEqual(manifest["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
