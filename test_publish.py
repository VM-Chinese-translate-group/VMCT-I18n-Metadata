import json
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
import publish


class ManifestTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.enterContext(chdir(work.name))
        Path("mods").mkdir()
        self.source = Path("mods/example.json")
        self.row = dict(target="example", targetVersion="2.0", minecraft="1.20.1", loader="forge",
                        forge="47.4.10", side="CLIENT", id="vmct_example", patchVersion="1.0",
                        distribution="resource", packageFormat=1, sha256="a"*64, bytes=123,
                        tag="example-" + "b"*40, targetSha256="c"*64)

    def test_shared_zip(self):
        self.source.write_text(json.dumps([self.row, dict(self.row,targetVersion="2.1",targetSha256="d"*64)]))
        rows, assets = publish.manifest()
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(assets), 1)
        self.assertNotEqual(rows[0]["targetSha256"], rows[1]["targetSha256"])
        self.assertEqual(rows[1]["distribution"], "resource")

    def test_reject_overlap(self):
        self.source.write_text(json.dumps([self.row, dict(self.row,side="BOTH")]))
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            publish.manifest()

    def test_early_requires_audited_target(self):
        self.source.write_text(json.dumps([dict(self.row,distribution="early")]))
        with self.assertRaisesRegex(ValueError, "audited"):
            publish.manifest()

    def test_mirror_network_failure_retries_but_invalid_bytes_do_not(self):
        from io import BytesIO
        from unittest.mock import patch
        from urllib.error import HTTPError
        url = publish.ESA + "fixture.zip"
        with patch.object(publish, "sleep"), patch.object(publish, "urlopen") as fetch:
            fetch.side_effect = [HTTPError(url, 525, "TLS", {}, None), BytesIO(b"abc")]
            self.assertEqual(publish.fetch(url, publish.sha256(b"abc").hexdigest(), 3), b"abc")
            self.assertEqual(fetch.call_count, 2)
            fetch.side_effect = [BytesIO(b"bad")]
            with self.assertRaisesRegex(ValueError, "mismatch"):
                publish.fetch(url, "0"*64, 3)
            self.assertEqual(fetch.call_count, 3)

    def test_two_builds_same_version(self):
        official = dict(self.row, targetSha256="d"*64, sha256="e"*64, patchVersion="1.1")
        self.source.write_text(json.dumps([self.row, official]))
        rows, assets = publish.manifest()
        self.assertEqual(len(assets), 2)
        text = publish.encode_catalog(rows, 1).decode()
        self.assertIn("count=1\nvariantCount=1\n", text)
        self.assertIn("patch.0.targetSha256=" + "c"*64, text)
        self.assertIn("patch.1.targetSha256=" + "d"*64, text)

    def test_unpinned_cannot_overlap(self):
        wildcard = self.row.copy()
        del wildcard["targetSha256"]
        for rows in ([wildcard, self.row], [self.row, wildcard]):
            self.source.write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError, "Overlapping"):
                publish.manifest()
