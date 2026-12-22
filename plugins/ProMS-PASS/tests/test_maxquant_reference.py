"""Search-reference matching uses verified FASTA content and preserves manifests."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.maxquant_reference import search_reference
from app.proteomics import PipelineError


class SearchReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.txt = self.project / "results/combined/txt"
        self.txt.mkdir(parents=True)
        self.reference = self.project / "reference"
        self.reference.mkdir()
        self.fasta = self.reference / "combined.fasta"
        self.fasta.write_bytes(b">P1 host protein\nAAAA\n>SCRav_1 viral protein\nKKKK\n")
        self.fasta_hash = hashlib.sha256(self.fasta.read_bytes()).hexdigest()
        self.config = self.root / "config"
        self.bundled = self.config / "maxquant-reference"
        self.bundled.mkdir(parents=True)
        self.annotation = self.bundled / "feature_table.txt.gz"
        self.annotation.write_bytes(b"fixture annotation bytes")
        self.metadata = {
            "filename": self.annotation.name,
            "sha256": hashlib.sha256(self.annotation.read_bytes()).hexdigest(),
            "assembly": "GCF_1.1",
            "annotation_release": "100",
            "compatible_fasta_sha256": [self.fasta_hash],
        }
        self.write_metadata()
        self.config_patch = patch("app.maxquant_reference.CONFIG_DIR", self.config)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    def write_metadata(self):
        (self.bundled / "reference.json").write_text(json.dumps(self.metadata), encoding="utf-8")

    def write_manifest(self, reference_name):
        (self.reference / "source_manifest.json").write_text(json.dumps({
            "combined_fasta": "D:\\original\\reference\\" + self.fasta.name,
            "reference_fasta": reference_name,
        }), encoding="utf-8")

    def test_known_fasta_without_manifest_pairs_verified_annotation(self):
        info = search_reference(self.txt)
        self.assertEqual(info["fasta_file"], str(self.fasta))
        self.assertEqual(info["fasta_sha256"], self.fasta_hash)
        self.assertEqual(info["reference_file"], str(self.annotation))
        self.assertEqual((info["assembly"], info["annotation_release"]), ("GCF_1.1", "100"))
        self.assertEqual(info["reference_match"], "verified_fasta_sha256")
        self.assertIn("建议配对同版基因注释（GCF_1.1 / AR100）", info["reference_notice"])

    def test_verified_content_remains_matched_after_rename(self):
        renamed = self.fasta.with_name("different-name.faa")
        self.fasta.rename(renamed)
        info = search_reference(self.txt)
        self.assertEqual(info["fasta_file"], str(renamed))
        self.assertEqual(info["reference_match"], "verified_fasta_sha256")

    def test_same_filename_with_changed_content_does_not_match(self):
        self.fasta.write_bytes(b">P1 unrelated protein\nTTTT\n")
        info = search_reference(self.txt)
        self.assertNotEqual(info["fasta_sha256"], self.fasta_hash)
        self.assertEqual(info["reference_file"], "")
        self.assertEqual(info["reference_match"], "")
        self.assertEqual((info["assembly"], info["annotation_release"]), ("", ""))

    def test_known_fasta_rejects_conflicting_manifest_versions(self):
        for name in ("GCF_2.1_AR100_protein.faa", "GCF_1.1_AR101_protein.faa"):
            with self.subTest(reference=name):
                self.write_manifest(name)
                with self.assertRaisesRegex(PipelineError, "已验证 FASTA"):
                    search_reference(self.txt)

    def test_known_fasta_completes_partial_manifest_version(self):
        self.write_manifest("GCF_1.1_protein.faa")
        info = search_reference(self.txt)
        self.assertEqual(info["annotation_release"], "100")
        self.assertEqual(info["reference_match"], "verified_fasta_sha256")

    def test_manifest_pairing_without_registered_fasta_remains_supported(self):
        self.fasta.write_bytes(b">P1 another compatible original search\nVVVV\n")
        self.write_manifest("GCF_1.1_AR100_protein.faa")
        self.metadata.pop("compatible_fasta_sha256")
        self.write_metadata()
        info = search_reference(self.txt)
        self.assertEqual(info["reference_file"], str(self.annotation))
        self.assertEqual(info["reference_match"], "source_manifest")
        self.assertEqual((info["assembly"], info["annotation_release"]), ("GCF_1.1", "100"))

    def test_verified_fasta_still_checks_annotation_integrity(self):
        self.annotation.write_bytes(b"damaged annotation")
        with self.assertRaisesRegex(PipelineError, "注释校验失败"):
            search_reference(self.txt)

    def test_multiple_unselected_fastas_do_not_guess_reference(self):
        (self.reference / "unrelated.fasta").write_bytes(b">P2 other\nVVVV\n")
        info = search_reference(self.txt)
        self.assertEqual(info["fasta_file"], "")
        self.assertEqual(info["fasta_sha256"], "")
        self.assertEqual(info["reference_file"], "")


if __name__ == "__main__":
    unittest.main()
