# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Exercise the creator's text preparation and read-only checks on actual package files."""

import codecs
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

from jiuwenswarm.common.plugin_encoding import check_plugin_encoding


_VALIDATOR = Path(__file__).resolve().parents[4] / (
    "jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/"
    "plugin-creator/scripts/validate_plugin.py"
)


def _gbk_plugin(tmp_path):
    package = tmp_path / "encoding-probe"
    (package / "skills" / "probe").mkdir(parents=True)
    (package / "tools").mkdir()
    fields = {"zh": "灵感插件", "en": "Encoding probe"}
    manifest = {
        "id": package.name, "name": "Encoding probe", "description": "中文测试插件",
        "package_type": "plugin", "source": "local", "version": "1.0.0", "category": "Engineering",
        "display_name": fields, "display_description": fields, "default_init_input": fields,
        "tags": [fields] * 3, "quick_inputs": [fields] * 3,
        "skills": [{"dir": "./skills/probe", "mode": "all"}],
    }
    texts = {
        "manifest.json": json.dumps(manifest, ensure_ascii=False),
        "README.md": "# 中文说明\r\n第二行保留换行\r\n",
        "skills/probe/SKILL.md": "---\nname: probe\ndescription: 灵感技能\n---\n\n请回答测试成功。\n",
        "tools/helper.py": "# coding: gbk\nmessage = '中文工具'\n",
    }
    for name, text in texts.items():
        (package / name).write_bytes(text.encode("gbk"))
    return package, texts


def test_creator_cli_normalizes_gbk_before_real_hot_load(tmp_path):
    package, texts = _gbk_plugin(tmp_path)
    workspace = tmp_path / "session"
    workspace.mkdir()
    env = dict(os.environ, JIUWENSWARM_DATA_DIR=str(tmp_path / "data"), JIUWENSWARM_SESSION_WORKSPACE=str(workspace))
    completed = subprocess.run(
        [sys.executable, str(_VALIDATOR), str(package), "--normalize-encoding"],
        cwd=workspace, env=env, capture_output=True, encoding="utf-8", timeout=150,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr[-1200:]
    assert "RESULT: PASS" in completed.stdout
    for name, text in texts.items():
        assert f"{name}: GBK" in completed.stdout
        assert (package / name).read_bytes() == text.replace("coding: gbk", "coding: utf-8").encode()


def test_prepare_gbk_package_and_revalidate_without_modifying_utf8_or_binary_files(tmp_path):
    package, texts = _gbk_plugin(tmp_path)
    untouched = {
        "engine/bridge.mjs": b'const tokens = ["\x02", "\x18", "\x1f"];\r\n',
        "icon.png": b"\x89PNG\r\n\x1a\n\x00\xff",
        "notes.txt": "已经是 UTF-8 🚀".encode(),
        "plain.txt": b"ASCII\n",
        ".env": "不应修改".encode("gbk"),
        "node_modules/mod/index.js": "不应修改".encode("gbk"),
    }
    for name, data in untouched.items():
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_bytes(data)
    validate = runpy.run_path(str(_VALIDATOR))["validate_static"]
    _, invalid = validate(package)
    assert invalid.status == "FAIL" and "README.md (GBK)" in invalid.render()
    for name, text in texts.items():
        assert (package / name).read_bytes() == text.encode("gbk")
    quality, static = validate(package, normalize_encoding=True)
    assert quality.status == static.status == "PASS", quality.render() + static.render()
    assert len(quality.notes) == len(texts)
    for name, text in texts.items():
        assert f"{name}: GBK" in quality.render()
        assert (package / name).read_bytes() == text.replace("coding: gbk", "coding: utf-8").encode()
    for name, data in untouched.items():
        assert (package / name).read_bytes() == data
    assert check_plugin_encoding(package, normalize=True) == {}
    assert all(layer.status == "PASS" for layer in validate(package))


def test_creator_does_not_convert_an_unrelated_directory(tmp_path):
    (tmp_path / "manifest.json").write_bytes(b'{"name":"unrelated"}')
    original = "无关项目".encode("gbk")
    (tmp_path / "README.md").write_bytes(original)
    validate = runpy.run_path(str(_VALIDATOR))["validate_static"]
    _, static = validate(tmp_path, normalize_encoding=True)
    assert static.status == "FAIL" and "未转换文件" in static.render()
    assert (tmp_path / "README.md").read_bytes() == original


@pytest.mark.parametrize("prefix, codec, label", [
    (codecs.BOM_UTF8, "utf-8", "UTF-8 BOM"),
    (codecs.BOM_UTF16_LE, "utf-16-le", "UTF-16 LE"),
    (codecs.BOM_UTF16_BE, "utf-16-be", "UTF-16 BE"),
    (b"", "gb2312", "GBK"),
])
def test_normalization_preserves_character_content_and_line_endings(tmp_path, prefix, codec, label):
    content = "灵感测试\r\n第二行\n"
    file = tmp_path / "example.YAML"
    original = prefix + content.encode(codec)
    file.write_bytes(original)
    with pytest.raises(ValueError, match="example.YAML"):
        check_plugin_encoding(tmp_path)
    assert file.read_bytes() == original
    assert check_plugin_encoding(tmp_path, normalize=True) == {file.name: label}
    assert file.read_bytes() == content.encode()


@pytest.mark.parametrize("normalize", [False, True])
@pytest.mark.parametrize("content", [b"u\x00s\x00", "中文\x00".encode("utf-16")])
def test_rejects_decoded_nul_without_rewriting_text(tmp_path, normalize, content):
    file = tmp_path / "bridge.mjs"
    file.write_bytes(content)
    with pytest.raises(ValueError, match="bridge.mjs.*NUL"):
        check_plugin_encoding(tmp_path, normalize=normalize)
    assert file.read_bytes() == content


@pytest.mark.parametrize("unknown", [
    b"\xff\xff", b"\xe4\xb8", b"\xff\xfe\x00", b"\xef\xbb\xbf\xff",
    codecs.BOM_UTF32_LE + "文本".encode("utf-32-le"),
    "こんにちは".encode("shift_jis"),
    "灵感".encode() + b"\n" + "测试".encode("gbk"),
])
def test_undecodable_text_leaves_the_entire_package_unchanged(tmp_path, unknown):
    initial = {"a.md": "待转换".encode("gbk"), "b.json": unknown}
    for name, data in initial.items():
        (tmp_path / name).write_bytes(data)
    with pytest.raises(ValueError, match="b.json.*无法可靠识别"):
        check_plugin_encoding(tmp_path, normalize=True)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == initial


def test_links_cannot_rewrite_external_files(tmp_path):
    root = tmp_path / "plugin"
    root.mkdir()
    external = tmp_path / "outside.txt"
    original = "外部文件".encode("gbk")
    external.write_bytes(original)
    try:
        (root / "linked.txt").symlink_to(external)
    except OSError:
        pytest.skip("Creating symbolic links is unavailable")
    with pytest.raises(ValueError, match="UNSAFE_PATH"):
        check_plugin_encoding(root, normalize=True)
    assert external.read_bytes() == original
