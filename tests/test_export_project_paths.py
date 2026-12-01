#!/usr/bin/env python3
"""
PPT Master - Export project-path regression tests

Covers two export bugs:

1. SVGs converted straight from ``<project>/templates/`` (unused spec_lock
   layouts) could not resolve ``../images/...`` when the installed template
   spec is named ``design_spec.<kind>.<id>.md`` instead of ``design_spec.md``.
2. ``svg_to_pptx.py .`` named its exports ``_<timestamp>.pptx`` because the
   project name was taken from ``Path('.').name``.

Usage:
    python3 -m unittest discover -s tests
    python3 -m pytest tests            (when pytest is installed)

Dependencies:
    None (only uses standard library)
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent / 'skills' / 'ppt-master' / 'scripts'
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from project_utils import get_project_info, validate_project_structure  # noqa: E402
from resource_paths import (  # noqa: E402
    icon_search_dirs_for_svg,
    project_root_for_svg_path,
    resolve_external_image_reference,
)
from svg_to_pptx.drawingml.converter import (  # noqa: E402
    SvgNativeConversionError,
    _require_project_images,
)


PROJECT_DIR_NAME = 'creative-best-practices-promotional-email_ppt169_20261124'
TEMPLATE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1280 720">'
    '<image id="logo" x="0" y="0" width="10" height="10" '
    'preserveAspectRatio="xMidYMid meet" href="../images/logo.png"/>'
    '</svg>'
)


def _tiny_png() -> bytes:
    """Return a valid 1x1 RGBA PNG."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return (
            struct.pack('>I', len(data))
            + body
            + struct.pack('>I', zlib.crc32(body) & 0xFFFFFFFF)
        )

    header = struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b'\x00\x00\x00\x00\x00')
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', header)
        + chunk(b'IDAT', pixels)
        + chunk(b'IEND', b'')
    )


class _TempProjectCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name).resolve() / PROJECT_DIR_NAME
        (self.project / 'images').mkdir(parents=True)
        (self.project / 'images' / 'logo.png').write_bytes(_tiny_png())
        self.templates = self.project / 'templates'
        self.templates.mkdir()
        self.template_svg = self.templates / '03a_content.svg'
        self.template_svg.write_text(TEMPLATE_SVG, encoding='utf-8')


class InstalledTemplateSpecRootTests(_TempProjectCase):
    """Bug 1: templates/ with an installed design_spec.<kind>.<id>.md."""

    def setUp(self) -> None:
        super().setUp()
        (self.templates / 'design_spec.deck.x.md').write_text(
            '---\nkind: deck\n---\n', encoding='utf-8'
        )

    def test_project_root_is_parent_of_templates(self) -> None:
        self.assertEqual(project_root_for_svg_path(self.template_svg), self.project)
        self.assertEqual(project_root_for_svg_path(self.templates), self.project)

    def test_parent_images_reference_resolves(self) -> None:
        resolved = resolve_external_image_reference(self.templates, '../images/logo.png')
        self.assertEqual(resolved, self.project / 'images' / 'logo.png')

    def test_converter_accepts_template_image(self) -> None:
        root = ET.fromstring(TEMPLATE_SVG)
        try:
            _require_project_images(root, self.template_svg)
        except SvgNativeConversionError as exc:  # pragma: no cover - failure path
            self.fail(f'template image should resolve: {exc}')

    def test_project_icons_are_found_for_template_svgs(self) -> None:
        (self.project / 'icons').mkdir()
        icons_dir, _fallback = icon_search_dirs_for_svg(self.template_svg)
        self.assertEqual(icons_dir, self.project / 'icons')


class TemplateRootDetectionTests(_TempProjectCase):
    """Other templates/ layouts keep or gain the correct project root."""

    def test_template_workspace_spec_still_detected(self) -> None:
        (self.templates / 'design_spec.md').write_text('---\n---\n', encoding='utf-8')
        self.assertEqual(project_root_for_svg_path(self.template_svg), self.project)

    def test_project_markers_on_parent_detected(self) -> None:
        (self.project / 'spec_lock.md').write_text('lock\n', encoding='utf-8')
        self.assertEqual(project_root_for_svg_path(self.template_svg), self.project)

    def test_svg_output_sibling_detected(self) -> None:
        (self.project / 'svg_output').mkdir()
        self.assertEqual(project_root_for_svg_path(self.template_svg), self.project)

    def test_bare_templates_dir_stays_its_own_root(self) -> None:
        self.assertEqual(project_root_for_svg_path(self.template_svg), self.templates)
        self.assertIsNone(
            resolve_external_image_reference(self.templates, '../images/logo.png')
        )

    def test_svg_output_root_unchanged(self) -> None:
        svg_output = self.project / 'svg_output'
        svg_output.mkdir()
        self.assertEqual(project_root_for_svg_path(svg_output / '01.svg'), self.project)


class ProjectNameFromDotTests(_TempProjectCase):
    """Bug 2: the export name must come from the resolved project dir."""

    def test_get_project_info_resolves_dot(self) -> None:
        previous = Path.cwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, previous)

        info = get_project_info('.')
        self.assertEqual(info['dir_name'], PROJECT_DIR_NAME)
        self.assertEqual(info['name'], 'creative-best-practices-promotional-email')
        self.assertEqual(info['format'], 'ppt169')
        self.assertEqual(info['date'], '20261124')

    def test_get_project_info_path_object(self) -> None:
        previous = Path.cwd()
        os.chdir(self.project / 'templates')
        self.addCleanup(os.chdir, previous)

        info = get_project_info(str(Path('..')))
        self.assertEqual(info['name'], 'creative-best-practices-promotional-email')

    def test_validate_dot_reports_real_dir_name(self) -> None:
        previous = Path.cwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, previous)

        _valid, _errors, warnings = validate_project_structure('.')
        self.assertFalse(
            any('missing date suffix' in warning for warning in warnings),
            warnings,
        )


if __name__ == '__main__':
    unittest.main()
