import os
import sys
import argparse
import fitz  # PyMuPDF
from pathlib import Path

def convert_epub_to_pdf(input_path, output_path=None, fontsize=11, width=None, height=None):
    """
    Convert an EPUB file to a PDF file with layout options.
    """
    input_path = Path(input_path)
    if not input_path.exists():
        print(f"Error: File {input_path} does not exist.")
        return False

    if output_path is None:
        output_path = input_path.with_suffix('.pdf')
    else:
        output_path = Path(output_path)

    print(f"Converting: {input_path} -> {output_path}")
    print(f"Settings: fontsize={fontsize}, width={width}, height={height}")

    try:
        # Open the EPUB file
        doc = fitz.open(str(input_path))
        
        # Define layout rectangle
        # Default to A4 (595 x 842) if not specified
        # A4 size in points: 595 x 842
        default_width = 595
        default_height = 842
        
        target_width = width if width else default_width
        target_height = height if height else default_height
        
        rect = fitz.Rect(0, 0, target_width, target_height)

        # Trigger layout with specified options
        # enabling layout is required for EPUB to define pages
        doc.layout(rect=rect, fontsize=fontsize)
        
        # Convert to PDF bytes
        # PyMuPDF's convert_to_pdf creates a PDF from the current document state
        pdf_bytes = doc.convert_to_pdf()
        
        # Open the PDF bytes as a new document
        pdf_doc = fitz.open("pdf", pdf_bytes)
        
        # Save the PDF document
        pdf_doc.save(str(output_path))
        
        doc.close()
        pdf_doc.close()
        
        print("Successfully converted.")
        return True
    except Exception as e:
        print(f"Failed to convert {input_path}: {e}")
        return False

def batch_convert(input_dir, output_dir=None, fontsize=11, width=None, height=None):
    """
    Batch convert all EPUB files in a directory.
    """
    input_dir = Path(input_dir)
    if not input_dir.is_dir():
        print(f"Error: {input_dir} is not a directory.")
        return

    if output_dir:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

    epub_files = list(input_dir.glob('*.epub'))
    if not epub_files:
        print(f"No EPUB files found in {input_dir}")
        return

    print(f"Found {len(epub_files)} EPUB files. Starting conversion...")
    
    success_count = 0
    for epub_file in epub_files:
        if output_dir:
            out_file = output_dir / epub_file.with_suffix('.pdf').name
        else:
            out_file = epub_file.with_suffix('.pdf')
        
        if convert_epub_to_pdf(epub_file, out_file, fontsize=fontsize, width=width, height=height):
            success_count += 1
    
    print(f"\nBatch processing finished. Successfully converted {success_count}/{len(epub_files)} files.")

def main():
    parser = argparse.ArgumentParser(description="Convert EPUB files to PDF using PyMuPDF.")
    parser.add_argument("input", help="Path to an EPUB file or a directory containing EPUB files.")
    parser.add_argument("-o", "--output", help="Output file path (for single file) or output directory (for batch).")
    parser.add_argument("--fontsize", type=float, default=11, help="Font size in points (default: 11). Reduce this to fit more content.")
    parser.add_argument("--width", type=float, default=None, help="Page width in points (default: 595 for A4).")
    parser.add_argument("--height", type=float, default=None, help="Page height in points (default: 842 for A4).")
    
    args = parser.parse_args()

    input_path = Path(args.input)
    
    if input_path.is_dir():
        batch_convert(input_path, args.output, fontsize=args.fontsize, width=args.width, height=args.height)
    elif input_path.is_file():
        convert_epub_to_pdf(input_path, args.output, fontsize=args.fontsize, width=args.width, height=args.height)
    else:
        print(f"Error: Input {input_path} not found.")
        sys.exit(1)

if __name__ == "__main__":
    main()
