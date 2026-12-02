# Tasks: Better EPUB Generation

## Goal
Improve EPUB output quality to follow EPUB 3 best practices for readability, accessibility, and standards compliance.

## Issues Found in Current Implementation

### 1. **Missing/Incomplete Metadata**
- No `dc:date`, `dc:publisher`, `dc:rights` fields
- No unique identifier (ISBN or URI-based)
- Missing EPUB 3 `rendition` metadata (controls reader app behavior)
- No contributor info for edited works

### 2. **No Custom Stylesheet**
- Raw HTML with inline styles only
- Missing responsive typography (font-size, line-height, margins)
- No text-align justification (important for Bengali prose)
- Missing proper paragraph styling (indentation, spacing)
- No handling of long words (Bengali text overflow issues)
- Dark mode not considered

### 3. **Accessibility Gaps**
- No ARIA roles/attributes on chapters
- Missing `page-progression-direction="ltr"` for Bengali
- No `nav` type landmarks beyond TOC (page-list, cover)
- Missing explicit `role="doc-chapter"` on chapters

### 4. **Navigation Improvements**
- Guide entries incomplete (missing title reference)
- No page-list (back cover with page numbers)
- TOC could use better hierarchy support

### 5. **Image Handling**
- Chapter images not resized/optimized before embedding
- No max-width constraint on images in prose
- Cover image not properly constrained for readers

### 6. **EPUB Package Structure**
- No `metadata` for rendition (viewport, spread, orientation)
- Language set to `bn` but no region-specific variants
- Missing `media:active-class` for fixed-layout content

### 7. **Typography for Bengali**
- No specific font stack for Bengali scripts
- Missing ` hanging-punctuation` for better prose layout
- No `orphans/widows` control

## Implementation Plan

### Phase 1: Core Improvements (High Impact)
1. **Add comprehensive stylesheet** (`style.css`) with:
   - Bengali-optimized typography
   - Responsive design (mobile-first)
   - Dark mode support
   - Proper image constraints
   
2. **Enhance metadata** in `make_epub()`:
   - Add `dc:date` (publication date)
   - Add `dc:identifier` (URI-based ID)
   - Add `dc:publisher` 
   - Add rendition metadata for EPUB 3

3. **Apply stylesheet to all content**:
   - Embed `<link>` to stylesheet in each chapter
   - Add semantic classes to headings/paragraphs
   - Add ARIA roles for accessibility

### Phase 2: Navigation & Accessibility
4. **Improve navigation document**:
   - Add landmark navigation (cover, body matter)
   - Better structured TOC with nested sections if applicable

5. **Enhance spine and reading order**:
   - Add `page-progression-direction` attribute
   - Ensure proper reading sequence

### Phase 3: Content Enhancement
6. **Improve chapter content structure**:
   - Wrap chapter content in `<article>` with proper roles
   - Add paragraph styling classes
   - Better heading hierarchy

7. **Image optimization**:
   - Add CSS constraints for inline images
   - Optional: resize images on embed (configurable)

## Files to Modify
- `epub_builder.py` (main changes)
- `app.py` (optional: add UI for new options like style themes)

## Acceptance Criteria
- All generated EPUBs pass `epub_verifier.py` with no errors
- EPUBs render correctly in major readers (Calibre, Apple Books, Google Play Books)
- Text is properly justified with good line-height for Bengali
- Images don't overflow page margins
- Navigation is accessible in all reader apps