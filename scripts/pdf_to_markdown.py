import pathlib
import pymupdf4llm
from rich.console import Console

console = Console()

PDF_DIR = "../42_subjects/Piscine_Mobile/Pdf"
MD_DIR = "../42_subjects/Piscine_Mobile/Md"


class PdfToMarkdown:
    def __init__(self, pdf_dir: str, md_dir: str):
        self.pdf_dir = pathlib.Path(pdf_dir)
        self.md_dir = pathlib.Path(md_dir)
        self.console = Console()

    def convert_pdf_to_md(self):
        # Vérifier que le dossier PDF existe
        if not self.pdf_dir.exists():
            self.console.print(f"[red]Dossier introuvable : {self.pdf_dir}[/red]")
            return

        # Créer le dossier de destination s'il n'existe pas
        self.md_dir.mkdir(parents=True, exist_ok=True)

        # Récupérer tous les fichiers PDF
        pdf_files = list(self.pdf_dir.glob("*.pdf"))
        if not pdf_files:
            self.console.print(f"[red]Aucun PDF trouvé dans {self.pdf_dir}[/red]")
            return

        self.console.print(f"\n[green]📁 {len(pdf_files)} PDFs trouvés :[/green]")
        for pdf_file in pdf_files:
            self.console.print(f"   • {pdf_file.name}")

        # Convertir chaque PDF en Markdown
        self.console.print(f"\n[cyan]🔄 Conversion en cours...[/cyan]")
        for pdf_file in pdf_files:
            try:
                markdown = pymupdf4llm.to_markdown(str(pdf_file))
                md_file = self.md_dir / pdf_file.with_suffix(".md").name
                md_file.write_text(markdown, encoding="utf-8")
                self.console.print(f"   ✓ {pdf_file.name} → {md_file.name}")
            except Exception as e:
                self.console.print(f"   [red]✗ Erreur {pdf_file.name}: {e}[/red]")

        self.console.print(f"\n[green]✅ Conversion terminée![/green]")


def main():
    converter = PdfToMarkdown(PDF_DIR, MD_DIR)
    converter.convert_pdf_to_md()


if __name__ == "__main__":
    main()
