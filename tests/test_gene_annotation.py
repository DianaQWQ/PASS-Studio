"""Annotation identity, source preservation and downstream identifier checks."""
import csv
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from app import gene_annotation as annotation, david_analysis, presets
from app.gene_reference import GeneReference, read_reference, write_reference
from app.proteomics import PipelineError, RunResult


class GeneAnnotationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="proms-annotation-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runs = self.root / "runs"
        self.source = self.root / "input.xlsx"
        book = Workbook()
        for sheet in (book.active, book.create_sheet("Up"), book.create_sheet("Down")):
            sheet.append(("Protein accession", "Gene name", "Protein description", "FC"))
            for accession, gene in (("XP_1.1", "LOC101"), ("XP_2.1", "LOC102"), ("XP_3.1", "LOC103"), ("XP_4.1", "LOC104"), ("", "DUAL")):
                sheet.append((accession, gene, "annotated protein [Siniperca chuatsi]", "=1+2"))
        book.active.title = "All"
        book.save(self.source)
        self.reference = self.root / "reference.csv"
        write_reference(self.reference, [
            GeneReference("119488", "101", "geneA", description="Protein A", protein_accession=("XP_1.1",), source="test reference"),
            GeneReference("119488", "102", "LOC102", source="test reference"),
            GeneReference("9606", "103", "wrongSpecies", source="test reference"),
            GeneReference("119488", "105", "one", synonyms=("DUAL",), source="test reference"),
            GeneReference("119488", "106", "two", synonyms=("DUAL",), source="test reference"),
        ])

    def run_annotation(self):
        with patch.object(annotation, "RUNS_DIR", self.runs):
            return annotation.run_gene_annotation(self.source, "protein", "Siniperca chuatsi", "119488", self.reference)

    def test_preserves_original_cells_and_marks_ambiguous_and_unverified(self):
        original = self.source.read_bytes()
        result = self.run_annotation()
        self.assertEqual(self.source.read_bytes(), original)
        source = load_workbook(self.source, data_only=False)
        output = load_workbook(result.files["注释结果 Excel"], data_only=False)
        for sheet in source:
            before = list(sheet.values)
            after = list(output[sheet.title].values)
            self.assertEqual(before, [row[:4] for row in after])
        rows = list(output["All"].values)
        self.assertEqual([row[4] for row in rows[1:]], ["geneA", "LOC102", "LOC103", "LOC104", "DUAL"])
        self.assertEqual([row[6] for row in rows[1:]], ["confirmed", "still_LOC", "unverified_id", "unverified_id", "ambiguous"])
        self.assertEqual(rows[1][3], "=1+2")
        self.assertEqual(result.metrics["loc_named"], "1")
        annotation.load_gene_annotation_result(result.run_dir)
        source.close()
        output.close()

    def test_entrez_preparation_only_uses_verified_native_identifiers(self):
        result = self.run_annotation()
        with patch.object(david_analysis, "RUNS_DIR", self.runs):
            prepared = david_analysis.run_david_analysis(result.run_dir, "protein", "up", "Siniperca chuatsi", "",
                prepare_only=True, id_type="ENTREZ_GENE_ID")
        with prepared.files["基因列表 CSV"].open(encoding="utf-8-sig") as handle:
            self.assertEqual(list(csv.DictReader(handle)), [{"gene_id": "101"}, {"gene_id": "102"}])
        self.assertEqual(prepared.metrics["id_type"], "ENTREZ_GENE_ID")
        with self.assertRaisesRegex(PipelineError, "物种"):
            david_analysis.run_david_analysis(result.run_dir, "protein", "up", "Danio rerio", "", prepare_only=True)
        path = result.files["注释结果 Excel"]
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaisesRegex(PipelineError, "校验"):
            annotation.load_gene_annotation_result(result.run_dir)

    def test_preset_routes_annotation_to_entrez_and_preserves_older_stages(self):
        preset = presets.WorkflowPreset(name="annotation chain", stages=("gene_annotation", "david_enrichment"),
            design_file=presets.DEFAULT_DESIGN, analysis={}, plot={},
            annotation_settings={"dataset": "protein", "species": "Siniperca chuatsi", "taxonomy_id": "119488", "reference_file": str(self.reference)},
            david_settings={"dataset": "protein", "direction": "down", "species": "Siniperca chuatsi"})
        def fake_online(source, dataset, direction, species, email, **kwargs):
            self.assertEqual(kwargs["id_type"], "ENTREZ_GENE_ID")
            self.assertEqual(annotation.load_gene_annotation_result(source).metrics["dataset"], "protein")
            return RunResult(Path(source), {"status": "complete"}, {"GO Chart": Path(source)/"go.csv", "KEGG Chart": Path(source)/"kegg.csv"}, "")
        with patch.object(annotation, "RUNS_DIR", self.runs), patch.object(presets, "RUNS_DIR", self.runs), patch.object(presets, "run_david_analysis", side_effect=fake_online):
            result = presets.run_batch(preset, [presets.BatchItem(label="test", preprocess_dir=str(self.source))])
        self.assertEqual(result.status, "complete")
        self.assertIn("gene_annotation", result.items[0].stage_results)

    def test_reference_jsonl_scope_and_pre_cancel(self):
        reference = self.root / "reference.jsonl"
        reference.write_text('{"gene":{"gene_id":"101","tax_id":"119488","symbol":"geneA"}}\n', encoding="utf-8")
        self.assertEqual(read_reference(reference)[0].gene_id, "101")
        event = threading.Event()
        event.set()
        with patch.object(annotation, "RUNS_DIR", self.runs), self.assertRaises(PipelineError):
            annotation.run_gene_annotation(self.source, "protein", "Siniperca chuatsi", "119488", self.reference, event)
        self.assertFalse(self.runs.exists())


if __name__ == "__main__":
    unittest.main()
