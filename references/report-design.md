---
version: alpha
name: PrivateLedger
description: Minimal, trustworthy financial reporting aesthetic. Architectural minimalism for personal wealth data — clean, high-contrast, no visual noise.
colors:
  primary: "#0F172A"
  secondary: "#64748B"
  accent: "#0EA5E9"
  income: "#059669"
  expense: "#DC2626"
  neutral: "#F8FAFC"
  text: "#1E293B"
  text-light: "#64748B"
typography:
  h1:
    fontFamily: Arial Unicode
    fontSize: 16pt
    fontWeight: 700
    lineHeight: 1.2
  h2:
    fontFamily: Arial Unicode
    fontSize: 11pt
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: Arial Unicode
    fontSize: 9pt
    fontWeight: 400
    lineHeight: 1.4
  small:
    fontFamily: Arial Unicode
    fontSize: 7.5pt
    fontWeight: 400
rounded:
  sm: 3pt
  md: 6pt
spacing:
  xs: 4pt
  sm: 8pt
  md: 12pt
  lg: 18pt
  xl: 28pt
components:
  header:
    backgroundColor: "{colors.primary}"
    textColor: "#FFFFFF"
    padding: "{spacing.md}"
  kpi-card:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.text}"
    accentColor: "{colors.accent}"
    rounded: "{rounded.md}"
    padding: "{spacing.md}"
  section:
    padding: "{spacing.lg}"
    gap: "{spacing.md}"
  disclaimer:
    textColor: "{colors.text-light}"
    fontSize: "{typography.small.fontSize}"
    padding-top: "{spacing.md}"
---

## Scope

The tokens in the front matter apply to the **period report** (`scripts/generate_report.py`, `DESIGN` dict). The **full report** (`scripts/generate_full_report.py`) uses its own warm palette — see the last section. Keep each script on its own palette; don't mix them.

## Overview

PrivateLedger uses architectural minimalism with journalistic clarity. Deep slate primary text on generous neutral backgrounds creates calm, trustworthy presentation of personal financial data. Accent blue is used sparingly for highlights and positive elements (income). Red/green for expense/income only where semantically necessary. No decorative elements, shadows, or clutter. Every pixel serves readability and calm analysis.

## Colors

- **Primary (#0F172A):** Headlines, key numbers, high-contrast text.
- **Secondary (#64748B):** Metadata, labels, subtle lines.
- **Accent (#0EA5E9):** Highlights, positive signals, subtle chart lines.
- **Income (#059669):** Positive cash flow elements.
- **Expense (#DC2626):** Outflow elements (used sparingly).
- **Neutral (#F8FAFC):** Card backgrounds and section fills.
- **Text / Text-light:** Main body and secondary text.

## Typography

Arial Unicode (or system equivalent) for full Chinese + Latin support. Hierarchy driven by weight and size, not multiple families. Tight leading for display, relaxed for body. Ample letter-spacing on small caps/labels only if needed.

## Layout & Spacing

4pt base scale. md (12pt) for most internal gaps, lg (18pt) between major sections, xl for page breaks. Generous left/right margins (≈18-20mm). Consistent vertical rhythm.

## Shapes

Modest rounded corners (sm/md). No heavy cards with shadows — light background fills and subtle horizontal rules only.

## Components

- **Header:** Deep primary bar with report title and period.
- **KPI cards:** Neutral background, clear number + label, subtle accent underline or dot.
- **Section:** Clear h2, followed by content with consistent internal spacing.
- **Charts:** Clean line/bar/pie with the palette above. Light grid, no 3D, sufficient contrast.
- **Disclaimer:** Small, secondary color, at the very bottom.

## Do's and Don'ts

- **Do** use the exact token colors for all elements.
- **Do** maintain generous margins and breathing room.
- **Do** use consistent spacing multiples.
- **Don't** add extra borders, icons, or decorative lines unless they carry meaning.
- **Don't** use bright or saturated colors outside the defined palette.
- **Don't** cram content — if it doesn't fit elegantly, split sections.

## Full Report Palette (generate_full_report.py)

Warm, paper-like palette defined as constants at the top of the script:

| Token | Hex | Use |
|---|---|---|
| BG | #EFEAE0 | Page / figure background |
| CARD | #E5DFD2 | Cards, axes background, zebra table rows |
| BLACK | #1A1A1A | Main text, table header |
| ORANGE | #CD6F47 | Accent, expense series, section underline |
| SAGE | #BDCEC0 | Grid, borders |
| DEEP | #6B8A6F | Income series |

Category series cycle through `CHART_COLORS` in the script.
