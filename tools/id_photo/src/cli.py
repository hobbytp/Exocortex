import click
import os
from PIL import Image
from src.validator import validate_image
from src.processor import remove_background, detect_face, calculate_crop_box, crop_with_padding, resize_image
from src.sheet import compose_sheet

SIZES = {
    '1inch': {'mm': (25, 35), 'px_300dpi': (295, 413)},
    '2inch': {'mm': (35, 49), 'px_300dpi': (413, 579)}
}

PAPERS = {
    "4x6": (101.6, 152.4),
    "5x7": (127, 177.8),
}


def _derive_sheet_output_path(sheet_output: str | None, *, output_dir: str, base_name: str, size_name: str, fmt: str, sheet: str) -> str:
    if sheet_output:
        root, ext = os.path.splitext(sheet_output)
        if ext:
            return f"{root}_{size_name}{ext}"
        return os.path.join(sheet_output, f"{base_name}_{size_name}_{sheet}.{fmt.lower()}")
    return os.path.join(output_dir, f"{base_name}_{size_name}_{sheet}.{fmt.lower()}")


def process_pipeline(
    input_path,
    output_dir,
    sizes,
    format,
    *,
    sheet: str | None,
    paper: str | None,
    copies: int | None,
    orientation: str,
    margin_mm: float,
    gap_mm: float,
    cut_lines: bool,
    sheet_output: str | None,
):
    """
    Orchestrates the ID photo generation process.
    """
    # Load image
    img = Image.open(input_path)
    
    # Remove background
    click.echo("Removing background...")
    img_no_bg = remove_background(img)
    
    # Detect face (on original or no_bg? original might be better for contrast, but no_bg is fine too)
    # Let's use no_bg for detection as background is white/clean.
    # But rembg output has white background now (from my processor).
    click.echo("Detecting face...")
    face_rect = detect_face(img_no_bg)
    
    if face_rect is None:
        raise ValueError("No face detected in the image.")
        
    base_name = os.path.splitext(os.path.basename(input_path))[0]
    
    for size_name in sizes:
        if size_name not in SIZES:
            continue
            
        click.echo(f"Processing {size_name}...")
        spec = SIZES[size_name]
        
        # Calculate crop
        crop_box = calculate_crop_box(img_no_bg.size, face_rect, spec['mm'])
        
        # Crop
        cropped = crop_with_padding(img_no_bg, crop_box, fill=(255, 255, 255))
        
        # Resize
        final_img = resize_image(cropped, spec['px_300dpi'])
        
        # Save
        output_filename = f"{base_name}_{size_name}.{format.lower()}"
        output_path = os.path.join(output_dir, output_filename)
        
        final_img.save(output_path, dpi=(300, 300))
        click.echo(f"Saved: {output_path}")

        if sheet:
            if paper is None:
                paper = "4x6" if sheet == "6inch" else "5x7"
            paper_mm = PAPERS.get(paper, PAPERS["5x7"])
            sheet_img = compose_sheet(
                photo=final_img,
                paper_mm=paper_mm,
                dpi=300,
                copies=copies,
                margin_mm=margin_mm,
                gap_mm=gap_mm,
                orientation=orientation,
                cut_lines=cut_lines,
            )
            layout = sheet_img.info.get("layout") or {}
            placed = layout.get("placed_copies")
            cols = layout.get("cols")
            rows = layout.get("rows")
            orientation_used = layout.get("orientation_used")
            if placed is not None and cols is not None and rows is not None and orientation_used is not None:
                click.echo(f"Sheet layout: {placed} pcs ({cols}x{rows}), {paper}, {orientation_used}")
            if copies is not None and placed is not None and placed < copies:
                click.echo(f"Requested {copies} copies, but only {placed} fit on {sheet}.")
            sheet_path = _derive_sheet_output_path(
                sheet_output,
                output_dir=output_dir,
                base_name=base_name,
                size_name=size_name,
                fmt=format,
                sheet=sheet,
            )
            sheet_img.save(sheet_path, dpi=(300, 300))
            click.echo(f"Saved sheet: {sheet_path}")

@click.command()
@click.option('--input', '-i', required=True, type=click.Path(exists=True), help='Input JPG image path')
@click.option('--output', '-o', type=click.Path(), help='Output directory', default=None)
@click.option('--size', '-s', multiple=True, type=click.Choice(['1inch', '2inch', 'all']), default=['all'], help='Output size(s)')
@click.option('--format', '-f', type=click.Choice(['JPG', 'PNG'], case_sensitive=False), default='JPG', help='Output format')
@click.option('--sheet', type=click.Choice(['6inch', '7inch']), default=None, help='Compose multiple photos on a sheet')
@click.option('--paper', type=click.Choice(['4x6', '5x7']), default=None, help='Paper size preset for sheet output')
@click.option('--copies', type=int, default=None, help='Number of copies on sheet (default: auto max)')
@click.option('--orientation', type=click.Choice(['auto', 'portrait', 'landscape']), default='auto', help='Sheet orientation')
@click.option('--margin-mm', type=float, default=5.0, help='Sheet margin in mm')
@click.option('--gap-mm', type=float, default=2.0, help='Gap between photos in mm')
@click.option('--cut-lines/--no-cut-lines', default=True, help='Draw cut guide lines')
@click.option('--sheet-output', type=click.Path(), default=None, help='Sheet output file path or directory')
def cli(input, output, size, format, sheet, paper, copies, orientation, margin_mm, gap_mm, cut_lines, sheet_output):
    """
    ID Photo Generator Tool.
    """
    try:
        # Validate
        click.echo(f"Validating {input}...")
        validate_image(input)
        
        # Determine output dir
        if output is None:
            output = os.path.dirname(os.path.abspath(input))
        
        if not os.path.exists(output):
            os.makedirs(output)
            
        # Determine sizes
        target_sizes = []
        if 'all' in size:
            target_sizes = ['1inch', '2inch']
        else:
            target_sizes = list(size)
            
        # Run pipeline
        process_pipeline(
            input,
            output,
            target_sizes,
            format,
            sheet=sheet,
            paper=paper,
            copies=copies,
            orientation=orientation,
            margin_mm=margin_mm,
            gap_mm=gap_mm,
            cut_lines=cut_lines,
            sheet_output=sheet_output,
        )
        
        click.echo("Done!")
        
    except Exception as e:
        click.echo(f"Error: {str(e)}", err=True)
        # exit(1) # Let click handle exit usually, or raise ClickException
        raise click.ClickException(str(e))

if __name__ == '__main__':
    cli()
