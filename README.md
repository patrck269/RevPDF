# RevPDF

A PDF editor for Windows covering the core feature set of Acrobat Pro. It ships as a standalone
program with its own installer: nothing else has to be installed to run it.

## Features

- **View**: continuous, single, two-page layouts; zoom, fit, rotate view; thumbnails, bookmarks, layers;
  find with match case and whole words; select and copy text; print with page range, scaling, duplex and grayscale.
- **Comment**: sticky notes, highlight, underline, strikeout, squiggly, text box, callout, typewriter, ink,
  line, arrow, rectangle, ellipse, polygon, polyline, cloud, stamps (standard and custom image), caret,
  file attachments; comments panel; properties; flatten.
- **Organize pages**: insert from files, blank pages or images; delete, rotate, reorder by drag and drop,
  duplicate, reverse, extract, replace, split, combine files, crop, page labels.
- **Edit**: change existing text in place with fonts, sizes, colors and alignment; add text; add, move, resize,
  replace, rotate, delete and save images; links; bookmarks; attachments; header and footer; watermark;
  background; Bates numbering.
- **Forms**: fill forms with JavaScript calculations, formatting and validation; create text, check box,
  radio, dropdown, list, button and signature fields; reset; flatten.
- **Fill & Sign**: place text, check marks, crosses, dots and lines; drawn, typed or image signatures.
- **Protect**: redaction (mark, find and redact including SSN/email/phone/card patterns, apply), sanitize hidden
  data, password security with AES-256 or AES-128 and permissions, certificate signatures from a PFX file or
  the Windows certificate store, signature validation, self-signed digital IDs.
- **Convert**: OCR, reduce file size, compare two PDFs, export to PNG/JPEG/TIFF, text, HTML and Word;
  create PDFs from images, the clipboard, blank pages or Office files (needs Microsoft Office);
  save as PDF/A-2b and check PDF/A conformance (built-in rule subset).
- Every edit can be undone and redone; unsaved edits are recovered after a crash; one RevPDF window
  receives every PDF opened from Explorer.

## Run from source

Requires Windows and Python 3.13 or later.

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
powershell -ExecutionPolicy Bypass -File packaging\fetch_vendor.ps1   # Ghostscript + OCR language data
.venv\Scripts\python -m revpdf [file.pdf ...]
```

Tests: `.venv\Scripts\python -m pytest -q`. End-to-end self test:
`.venv\Scripts\python -m revpdf --selftest build\selftest\report.json` (exit code 0 when every step passes).

## Build the program and the installer

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This downloads the bundled third-party files, renders the icon, builds `dist\RevPDF\RevPDF.exe` with
PyInstaller and `dist\RevPDFSetup.exe` with Inno Setup (installed through winget when missing).
The installer adds RevPDF to the "Open with" list for PDF files; Windows does not let installers make
themselves the default PDF program, so choose RevPDF under "Open with > Always" once.

## License

RevPDF is licensed under the GNU Affero General Public License v3.0 or later (see `LICENSE`), because it
builds on PyMuPDF/MuPDF and bundles Ghostscript, both AGPL. Distributing RevPDF means offering its source.
It also bundles Tesseract language data (Apache-2.0) and Lucide icons (ISC, see
`revpdf/resources/icons/LICENSE`).
