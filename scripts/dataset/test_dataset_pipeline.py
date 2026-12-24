#!/usr/bin/env python3
"""scripts/dataset/ 파이프라인 단위·오염 차단 테스트 (AI-Hub 510 공식 스키마 포함)."""

from __future__ import annotations

import contextlib
import io
import json
import tarfile
import zipfile
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import download_datasets  # noqa: E402
import remap_and_merge  # noqa: E402
import validate_splits  # noqa: E402
import aihub_labels
import aihub_selected
import prepare_selected


class SelectedArchiveTests(unittest.TestCase):
    @staticmethod
    def bundle(name, files):
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as z:
            for path, content in files.items():
                z.writestr(path, content)
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as tar:
            for offset, content in [(32, blob.getvalue()[32:]), (0, blob.getvalue()[:32])]:
                header = tarfile.TarInfo(name + ".zip.part" + str(offset))
                header.size = len(content)
                tar.addfile(header, io.BytesIO(content))
        stream.seek(0)
        return stream

    def test_selected_labels_and_images_keep_only_matching_ids(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "report"
            docs = {}
            for code in ["UC-18", "UC-09"]:
                docs[code + ".json"] = json.dumps({
                    "Raw data Info.": {"situation_ID": code, "resolution": [20, 20], "location_ID": "G02"},
                    "Source data Info.": {"source_data_ID": code},
                    "Learning data info.": {"annotation": []},
                })
            archive = root / "labels.tar"
            archive.write_bytes(self.bundle("VL_11_fire", docs).read())
            aihub_labels.scan(archive, report)
            jpeg = io.BytesIO()
            Image.new("RGB", (20, 20)).save(jpeg, "JPEG")
            images = self.bundle("VS_11_fire", {"UC-18.jpg": jpeg.getvalue(), "UC-09.jpg": b"ignored"})
            row = ["VL_11", "VS_11", "62680"]
            with mock.patch.object(aihub_selected, "open_bundle", return_value=images) as request:
                aihub_selected.fetch(report, row, "test")
                aihub_selected.fetch(report, row, "test")
                request.assert_called_once()
            with zipfile.ZipFile(report / "VS_11.zip") as z:
                self.assertEqual(z.namelist(), ["UC-18/UC-18.jpg"])
            records = io.StringIO()
            with mock.patch.object(prepare_selected, "OUT", root), mock.patch.dict(
                prepare_selected.EXPECTED, {"VS_11": 1}
            ):
                prepare_selected.convert(report, "VS_11", [], {}, set(), records)
            self.assertEqual(json.loads(records.getvalue())["split"], "val")
            self.assertEqual((root / "val/labels/UC-18.txt").read_bytes(), b"")

    def test_invalid_filekey_cannot_start_download(self):
        with self.assertRaises(ValueError):
            aihub_selected.fetch(Path("."), ["VL_11", "VS_11", "62638"], "test")


def _write_fake_image(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def _write_yolo_dataset(
    root: Path, names: list[str], samples: dict[str, list[tuple[str, bytes, str]]]
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    yaml_lines = ["names:"] + [f"  - {n}" for n in names]
    (root / "data.yaml").write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")
    for split, items in samples.items():
        for fname, img_bytes, label_txt in items:
            _write_fake_image(root / split / "images" / f"{fname}.jpg", img_bytes)
            lbl = root / split / "labels" / f"{fname}.txt"
            lbl.parent.mkdir(parents=True, exist_ok=True)
            lbl.write_text(label_txt, encoding="utf-8")


def _aihub_510_json(
    *,
    location_id: str,
    situation_id: str,
    annotations: list[dict],
) -> dict:
    """AI-Hub 물류창고 내 작업 안전(dataSetSn=510) 공식 JSON 구조."""
    return {
        "Raw data Info.": {
            "raw_data_ID": f"L-211211_{location_id}_I_{situation_id}_001",
            "location_ID": location_id,
            "process_ID": "I",
            "situation_ID": situation_id,
            "resolution": [1920, 1080],
            "date": "2021-12-15",
            "file_extension": "mp4",
        },
        "Source data Info.": {
            "source_data_ID": f"L-211211_{location_id}_I_{situation_id}_001_0001",
            "file_extension": "jpg",
        },
        "Learning data info.": {
            "path": "./labels",
            "json_data_ID": f"L-211211_{location_id}_I_{situation_id}_001_0001",
            "file_extension": "json",
            "annotation": annotations,
        },
    }


class DatasetPipelineTest(unittest.TestCase):
    def test_pallet_is_not_a_wood_crate(self) -> None:
        """팔레트를 나무상자로 배우면 빈 팔레트를 상자로 센다."""
        manifest = json.loads(Path(remap_and_merge.__file__).with_name("manifest.json").read_text(encoding="utf-8"))
        _, lookup = remap_and_merge.build_alias_lookup(manifest)
        self.assertEqual(lookup[remap_and_merge.normalize_label("Wooden Crate")], 2)
        for name in ("pallet", "Wood Pallet", "wooden-pallet"):
            self.assertNotIn(remap_and_merge.normalize_label(name), lookup)

    def test_download_dry_run_all_and_aihub(self) -> None:
        self.assertEqual(download_datasets.main(["--source", "all"]), 0)
        self.assertEqual(download_datasets.main(["--source", "all_aihub", "--aihub-filekeys", "111,222"]), 0)

    def test_download_execute_requires_license_confirm(self) -> None:
        self.assertEqual(download_datasets.main(["--source", "roboflow_jerrycans", "--execute"]), 2)
        self.assertEqual(download_datasets.main(["--source", "aihub_warehouse_510", "--execute"]), 2)

    def test_aihubshell_commands_guards_and_key_redaction(self) -> None:
        self.assertEqual(
            download_datasets.build_aihubshell_list_cmd(510),
            ["aihubshell", "-mode", "l", "-datasetkey", "510"],
        )
        self.assertEqual(
            download_datasets.build_aihubshell_download_cmd(510, "SECRET", "111,222"),
            ["aihubshell", "-mode", "d", "-datasetkey", "510", "-filekey", "111,222", "-aihubapikey", "SECRET"],
        )
        entry = {
            "id": "aihub_warehouse_510",
            "provider": "aihub",
            "datasetkey": 510,
            "url": "https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=510",
            "license": "AI-Hub Domestic",
            "origin": "public",
            "is_synthetic": False,
            "expected_format": "aihub_510_json",
            "total_size_gb": 522.61,
        }
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "ah"
            # 1) aihubshell 미설치 차단
            with mock.patch.object(download_datasets.shutil, "which", return_value=None):
                self.assertEqual(
                    download_datasets.download_aihub_dataset(entry, target, "SECRET", "111", False), 2
                )
            # 2) filekeys 없이 전체(522.61GB) 다운로드 시도 차단
            with mock.patch.object(download_datasets.shutil, "which", return_value="/usr/local/bin/aihubshell"):
                self.assertEqual(
                    download_datasets.download_aihub_dataset(entry, target, "SECRET", None, False), 2
                )
            # 3) 실행 로그 내 API 키 마스킹 + source_meta.json 생성 확인
            fake_rc = mock.Mock(returncode=0)
            stdout_buf = io.StringIO()
            with (
                mock.patch.object(download_datasets.shutil, "which", return_value="/usr/local/bin/aihubshell"),
                mock.patch.object(download_datasets.subprocess, "run", return_value=fake_rc) as m_run,
                contextlib.redirect_stdout(stdout_buf),
            ):
                rc = download_datasets.download_aihub_dataset(entry, target, "SUPER_SECRET_KEY", "111", False)
            self.assertEqual(rc, 0)
            self.assertNotIn("SUPER_SECRET_KEY", stdout_buf.getvalue())
            self.assertIn("<REDACTED>", stdout_buf.getvalue())
            m_run.assert_called_once()
            meta = json.loads((target / "source_meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["allowed_splits"], ["train", "val"])
            self.assertEqual(meta["datasetkey"], 510)

    def test_aihub_510_official_schema_mapping_filters_and_location_grouping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw = t / "raw"
            ah = raw / "aihub_warehouse_510"
            out_default = t / "out_default"
            out_opt = t / "out_opt"

            # 샘플 1: G18 / UC-18 (소화기 SO-12 + 작업자 WO-01 + 그룹 SO-02 + 핸드파레트카 WO-05 polygon + 미매핑 SO-21)
            _write_fake_image(ah / "s1.jpg", b"AIHUB_S1")
            (ah / "s1.json").write_text(
                json.dumps(
                    _aihub_510_json(
                        location_id="G18",
                        situation_id="UC-18",
                        annotations=[
                            {"class_id": "WO-01", "type": "box", "coord": [100, 100, 200, 400]},
                            {"class_id": "SO-12", "type": "box", "coord": [500, 300, 120, 250]},
                            {"class_id": "SO-02", "type": "box", "coord": [700, 300, 300, 300]},
                            {
                                "class_id": "WO-05",
                                "type": "polygon",
                                "coord": [900, 500, 1100, 500, 1100, 700, 900, 700],
                            },
                            {"class_id": "SO-21", "type": "box", "coord": [10, 10, 50, 50]},
                        ],
                    )
                ),
                encoding="utf-8",
            )
            # 샘플 2: 동일 창고 G18 / UC-20 -> s1과 반드시 같은 split이어야 함!
            _write_fake_image(ah / "s2.jpg", b"AIHUB_S2")
            (ah / "s2.json").write_text(
                json.dumps(
                    _aihub_510_json(
                        location_id="G18",
                        situation_id="UC-20",
                        annotations=[
                            {"class_id": "SO-03", "type": "box", "coord": [200, 200, 150, 150]},
                            {"class_id": "WO-06", "type": "box", "coord": [400, 200, 250, 300]},
                        ],
                    )
                ),
                encoding="utf-8",
            )
            # 샘플 3: 필터 제외 대상 UC-99
            _write_fake_image(ah / "s3.jpg", b"AIHUB_S3")
            (ah / "s3.json").write_text(
                json.dumps(
                    _aihub_510_json(
                        location_id="B02",
                        situation_id="UC-99",
                        annotations=[{"class_id": "WO-07", "type": "box", "coord": [100, 100, 200, 200]}],
                    )
                ),
                encoding="utf-8",
            )

            # 기본 실행 (SO-02 제외, 전체 상황 포함)
            rc = remap_and_merge.main(["--raw-dir", str(raw), "--out-dir", str(out_default)])
            self.assertEqual(rc, 0)
            rep = json.loads((out_default / "remap_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["total_images"], 3)
            self.assertIn("SO-02", rep["dropped_classes"])
            self.assertIn("SO-21", rep["dropped_classes"])

            recs = [
                json.loads(line)
                for line in (out_default / "manifest_records.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            g18_splits = {r["split"] for r in recs if r["capture_group"] == "aihub_G18"}
            self.assertEqual(len(g18_splits), 1, f"G18 프레임이 서로 다른 split에 섞임: {g18_splits}")
            self.assertTrue(all(r["split"] in ("train", "val") for r in recs))

            # 옵션 실행 (--include-aihub-group-boxes + --aihub-situations UC-18,UC-20 + --max-aihub-images 2)
            rc2 = remap_and_merge.main(
                [
                    "--raw-dir", str(raw),
                    "--out-dir", str(out_opt),
                    "--include-aihub-group-boxes",
                    "--aihub-situations", "UC-18,UC-20",
                    "--max-aihub-images", "2",
                ]
            )
            self.assertEqual(rc2, 0)
            rep2 = json.loads((out_opt / "remap_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep2["total_images"], 2)
            self.assertNotIn("SO-02", rep2["dropped_classes"])
            all_boxes = {}
            for sp_map in rep2["class_box_counts"].values():
                for k, v in sp_map.items():
                    all_boxes[k] = all_boxes.get(k, 0) + v
            self.assertEqual(all_boxes.get("person"), 1)
            self.assertEqual(all_boxes.get("fire_extinguisher"), 1)
            self.assertEqual(all_boxes.get("cardboard_box"), 2)  # SO-02 + SO-03
            self.assertEqual(all_boxes.get("hand_cart"), 2)  # WO-05(polygon) + WO-06

            val_res = validate_splits.run_validation(out_opt, num_classes=6)
            self.assertTrue(val_res["passed"], val_res["violations"])

    def test_remap_merge_and_validate_clean_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw = t / "raw"
            syn = t / "synthetic"
            real_eval = t / "real_eval"
            out = t / "processed"

            _write_yolo_dataset(
                raw / "roboflow_fire_extinguisher_z5atr",
                ["Fire_Extinguisher", "Sounders"],
                {
                    "train": [("fe1", b"IMG_FE_1", "0 0.5 0.5 0.2 0.4\n1 0.1 0.1 0.1 0.1\n")],
                    "valid": [("fe2", b"IMG_FE_2", "0 0.4 0.5 0.2 0.3\n")],
                    "test": [("fe3", b"IMG_FE_3", "0 0.6 0.5 0.2 0.3\n")],
                },
            )
            _write_yolo_dataset(
                syn, ["jerrycan"], {"train": [("syn1", b"IMG_SYN_1", "0 0.5 0.5 0.3 0.3\n")]}
            )
            _write_yolo_dataset(
                real_eval,
                ["jerrycan", "Fire Extinguisher"],
                {"test": [("eval1", b"IMG_REAL_EVAL_1", "0 0.5 0.5 0.2 0.3\n1 0.2 0.5 0.1 0.2\n")]},
            )

            rc = remap_and_merge.main(
                [
                    "--raw-dir", str(raw),
                    "--synthetic-dir", str(syn),
                    "--real-eval-dir", str(real_eval),
                    "--real-eval-group", "lab_roomB_2026-12-25",
                    "--out-dir", str(out),
                ]
            )
            self.assertEqual(rc, 0)
            report = json.loads((out / "remap_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["split_image_counts"].get("test"), 1)
            self.assertIn("Sounders", report["dropped_classes"])
            val_res = validate_splits.run_validation(out, num_classes=6, require_test_non_empty=True)
            self.assertTrue(val_res["passed"], val_res["violations"])

    def test_validate_catches_synthetic_in_test(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "processed"
            _write_fake_image(out / "test" / "images" / "s1.jpg", b"SYN_LEAK")
            lbl = out / "test" / "labels" / "s1.txt"
            lbl.parent.mkdir(parents=True, exist_ok=True)
            lbl.write_text("4 0.5 0.5 0.2 0.2\n", encoding="utf-8")
            (out / "manifest_records.jsonl").write_text(
                json.dumps(
                    {
                        "sample_id": "s1",
                        "split": "test",
                        "origin": "synthetic",
                        "is_synthetic": True,
                        "source_dataset": "syn",
                        "source_path": "/tmp/syn/s1.jpg",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            res = validate_splits.run_validation(out, num_classes=6)
            self.assertFalse(res["passed"])
            self.assertIn("chk_no_synthetic_in_test", {v["check"] for v in res["violations"]})

    def test_validate_catches_public_and_ref_and_duplicates_and_group_and_bbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "processed"
            _write_fake_image(out / "train" / "images" / "a.jpg", b"DUP_BYTES")
            _write_fake_image(out / "test" / "images" / "b.jpg", b"DUP_BYTES")
            for p, txt in [
                (out / "train" / "labels" / "a.txt", "0 0.5 0.5 0.2 0.2\n"),
                (out / "test" / "labels" / "b.txt", "9 1.5 0.5 0.0 0.2\n"),
            ]:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(txt, encoding="utf-8")

            records = [
                {
                    "sample_id": "a",
                    "split": "train",
                    "origin": "real_capture",
                    "is_synthetic": False,
                    "capture_group": "roomA_day1",
                    "source_path": "/data/image-search/ref.jpg",
                },
                {
                    "sample_id": "b",
                    "split": "test",
                    "origin": "public",
                    "is_synthetic": False,
                    "capture_group": "roomA_day1",
                    "source_path": "/data/raw/pub/b.jpg",
                },
            ]
            (out / "manifest_records.jsonl").write_text(
                "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
            )

            res = validate_splits.run_validation(out, num_classes=6)
            self.assertFalse(res["passed"])
            checks = {v["check"] for v in res["violations"]}
            self.assertTrue(
                {
                    "chk_no_public_in_test",
                    "chk_no_reference_images_leaked",
                    "chk_no_exact_duplicate_across_splits",
                    "chk_location_time_group_separation",
                    "chk_label_integrity",
                }.issubset(checks)
            )

    def test_remap_rejects_image_search_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "image-search" / "fake_ds"
            _write_yolo_dataset(bad, ["jerrycan"], {"train": [("x", b"1", "0 0.5 0.5 0.2 0.2\n")]})
            with self.assertRaises(ValueError):
                remap_and_merge.process_yolo_dir(
                    bad,
                    dataset_id="bad",
                    origin="public",
                    is_synthetic=False,
                    license_name="unknown",
                    capture_group=None,
                    force_split=None,
                    val_ratio=0.1,
                    lookup={"jerrycan": 4},
                    out_dir=Path(tmp) / "out",
                    seen_hashes={},
                    records=[],
                    dropped_classes=__import__("collections").Counter(),
                    class_counts={
                        "train": __import__("collections").Counter(),
                        "val": __import__("collections").Counter(),
                        "test": __import__("collections").Counter(),
                    },
                    errors=[],
                )

    def test_aihub_510_ua_uc_preset_empty_negative_and_so22_candidates(self) -> None:
        manifest = json.loads(
            (Path(__file__).resolve().parent / "manifest.json").read_text(encoding="utf-8")
        )
        ref = manifest["aihub_reference_codes"]
        self.assertEqual(
            ref["default_recommended_situations"],
            ["UA-02", "UA-04", "UC-18", "UC-19", "UC-20"],
        )
        self.assertIn("UA-02", ref["recommended_situation_filters"])
        self.assertIn("UA-04", ref["recommended_situation_filters"])
        self.assertIn("UC-02", ref["recommended_situation_filters"])
        self.assertNotIn("UC-04", ref["recommended_situation_filters"])

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw = t / "raw"
            ah = raw / "aihub_warehouse_510"
            out = t / "processed"

            # 1) UC-18: 매핑 객체 0개(소화기 미비치 배경) -> --keep-empty-for-situations UC-18 시 보존
            _write_fake_image(ah / "neg_uc18.jpg", b"NEG_UC18")
            (ah / "neg_uc18.json").write_text(
                json.dumps(
                    _aihub_510_json(
                        location_id="G01",
                        situation_id="UC-18",
                        annotations=[{"class_id": "SO-16", "type": "box", "coord": [0, 0, 100, 100]}],
                    )
                ),
                encoding="utf-8",
            )
            # 2) UA-02: SO-22(가연물·석유통) 단독 -> jerrycan 자동 매핑 금지 + review_candidates_so22.jsonl 기록
            _write_fake_image(ah / "ua02_so22.jpg", b"UA02_SO22")
            (ah / "ua02_so22.json").write_text(
                json.dumps(
                    _aihub_510_json(
                        location_id="G02",
                        situation_id="UA-02",
                        annotations=[{"class_id": "SO-22", "type": "box", "coord": [10, 10, 200, 200]}],
                    )
                ),
                encoding="utf-8",
            )
            # 3) UA-04: 작업자 + SO-22 혼합 -> 작업자만 매핑되고 SO-22는 수동 선별 목록 기록
            _write_fake_image(ah / "ua04_mix.jpg", b"UA04_MIX")
            (ah / "ua04_mix.json").write_text(
                json.dumps(
                    _aihub_510_json(
                        location_id="G03",
                        situation_id="UA-04",
                        annotations=[
                            {"class_id": "WO-01", "type": "box", "coord": [100, 100, 150, 350]},
                            {"class_id": "SO-22", "type": "box", "coord": [400, 400, 200, 200]},
                        ],
                    )
                ),
                encoding="utf-8",
            )
            # 4) UC-19: 출입제한 구역 문 열림(매핑 객체 0개) -> UC-19는 빈 라벨 보존 목록 밖이므로 제외
            _write_fake_image(ah / "uc19_empty.jpg", b"UC19_EMPTY")
            (ah / "uc19_empty.json").write_text(
                json.dumps(
                    _aihub_510_json(
                        location_id="G04",
                        situation_id="UC-19",
                        annotations=[{"class_id": "SO-07", "type": "box", "coord": [0, 0, 500, 500]}],
                    )
                ),
                encoding="utf-8",
            )

            rc = remap_and_merge.main(
                [
                    "--raw-dir", str(raw),
                    "--out-dir", str(out),
                    "--aihub-situations", "UA-02,UA-04,UC-18,UC-19,UC-20",
                    "--keep-empty-for-situations", "UC-18",
                ]
            )
            self.assertEqual(rc, 0)
            rep = json.loads((out / "remap_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["total_images"], 2)  # neg_uc18(empty kept) + ua04_mix
            self.assertEqual(rep["negative_background_count"], 1)
            self.assertEqual(rep["aihub_situation_counts"], {"UC-18": 1, "UA-04": 1})
            self.assertEqual(rep["review_candidates"]["SO-22_count"], 2)
            # jerrycan 자동 매핑 절대 금지 확인
            all_box_cls = {k for sp in rep["class_box_counts"].values() for k in sp}
            self.assertNotIn("jerrycan", all_box_cls)
            self.assertIn("SO-22", rep["dropped_classes"])

            so22_lines = (out / "review_candidates_so22.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(so22_lines), 2)
            stems = {json.loads(line)["stem"] for line in so22_lines}
            self.assertEqual(stems, {"ua02_so22", "ua04_mix"})

            val_res = validate_splits.run_validation(out, num_classes=6)
            self.assertTrue(val_res["passed"], val_res["violations"])

    def test_run_aihub_510_wrapper_uses_valid_cli_flags(self) -> None:
        script_path = Path(__file__).resolve().parent / "run_aihub_510_pipeline.sh"
        script_txt = script_path.read_text(encoding="utf-8")
        # 잘못된 구버전 플래그 제거 및 실제 argparse 플래그 사용 검증
        for stale in ("--dataset ", "--raw-root ", "--processed-dir "):
            self.assertNotIn(stale, script_txt)
        for required in (
            "--source aihub_warehouse_510",
            "--raw-dir data/raw",
            "--dataset-dir data/processed",
            "--aihub-situations",
            "--keep-empty-for-situations",
            "UA-02,UA-04,UC-18,UC-19,UC-20",
            "--report-out data/processed/validation_report.json",
        ):
            self.assertIn(required, script_txt)


if __name__ == "__main__":
    unittest.main()
