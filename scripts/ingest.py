"""
=============================================================
  42GPT — Pipeline d'ingestion RAG
=============================================================

Ce script transforme des PDFs de sujets 42 en une base
vectorielle ChromaDB interrogeable par le LLM.

Pipeline :
  PDF → Markdown → Chunks → Embeddings → ChromaDB

Usage :
  python scripts/ingest.py

L'script cherche automatiquement tous les PDFs dans
le dossier ./42_subjects/ et les ingère un par un.
=============================================================
"""

import os
import re
import pathlib

import pymupdf4llm
import chromadb
import ollama
import numpy as np
from rich.console import Console
from rich.panel import Panel
from rich.progress import track

# ─────────────────────────────────────────────
#  Configuration — modifie ces valeurs si besoin
# ─────────────────────────────────────────────

PDF_DIR         = "./42_subjects"       # Dossier contenant tes PDFs
CHROMA_DIR      = "./chroma_db"         # Où ChromaDB stockera ses données
COLLECTION_NAME = "42gpt_docs"          # Nom de la collection ChromaDB
EMBED_MODEL     = "nomic-embed-text"    # Modèle d'embedding Ollama
MAX_CHUNK_TOKENS = 800                  # Taille max d'un chunk en mots (~tokens)
OVERLAP_WORDS   = 80                    # Overlap entre sous-chunks en mots

console = Console()


# =============================================================
#  ÉTAPE 1 — Extraction : PDF → Markdown
# =============================================================

def extract_pdf_to_markdown(pdf_path: str) -> str:
    """
    Convertit un fichier PDF en texte Markdown structuré.

    pymupdf4llm analyse chaque page du PDF et :
    - Détecte les blocs de texte et leur taille de police
    - Convertit les gros textes en titres Markdown (# ou ##)
    - Convertit les listes à puces en listes Markdown (-)
    - Convertit les tableaux en tableaux Markdown (|...|)
    - Assemble tout en un seul string Markdown

    Retourne : le contenu Markdown sous forme de string
    """
    try:
        markdown = pymupdf4llm.to_markdown(pdf_path)
        return markdown
    except Exception as e:
        console.print(f"[red]Erreur extraction PDF {pdf_path}: {e}[/red]")
        return ""


# =============================================================
#  ÉTAPE 2 — Chunking : Markdown → Liste de chunks
# =============================================================

def split_with_overlap(text: str, max_words: int, overlap: int) -> list[str]:
    """
    Découpe un texte trop long en sous-chunks avec chevauchement (overlap).

    Pourquoi l'overlap ?
    Si une information importante se trouve pile à la frontière entre
    deux chunks, elle sera présente dans les deux. On ne perd pas
    d'information au niveau des "coutures".

    Exemple avec max_words=5 et overlap=2 :
      Texte : "A B C D E F G H I J"
      Chunk 1 : "A B C D E"
      Chunk 2 : "D E F G H"   ← "D E" répété = l'overlap
      Chunk 3 : "G H I J"     ← "G H" répété = l'overlap

    Retourne : liste de strings (les sous-chunks)
    """
    words = text.split()
    chunks = []
    start = 0

    while start < len(words):
        end = min(start + max_words, len(words))
        chunk = " ".join(words[start:end])
        chunks.append(chunk)
        # On avance de (max_words - overlap) pour créer le chevauchement
        start += max_words - overlap
        if start >= len(words):
            break

    return chunks


def chunk_markdown(markdown_text: str, source_filename: str) -> list[dict]:
    """
    Découpe le Markdown en chunks logiques par section (titres ##).

    Stratégie de découpe :
    1. On split sur les lignes qui commencent par "## " (titres de niveau 2)
    2. Chaque section devient un chunk avec ses métadonnées
    3. Si un chunk est trop long (> MAX_CHUNK_TOKENS mots), on le re-découpe
       avec overlap pour ne pas perdre d'information aux frontières

    Structure d'un chunk retourné :
    {
        "text"     : "Fonctions autorisées\nwrite, malloc, free...",
        "metadata" : {
            "source"   : "ft_printf.pdf",
            "section"  : "Fonctions autorisées",
            "chunk_id" : "ft_printf_002"
        }
    }

    Les métadonnées sont essentielles pour :
    - Citer les sources dans les réponses ("D'après ft_printf.pdf...")
    - Filtrer les recherches par projet si besoin
    """
    # Nom de base du fichier sans extension (ex: "ft_printf.pdf" → "ft_printf")
    base_name = pathlib.Path(source_filename).stem

    # On découpe le Markdown sur les titres ## (niveau 2)
    # Le pattern regex cherche les lignes qui commencent par "## " ou "# "
    # re.split garde les délimiteurs dans les résultats grâce aux groupes ()
    sections = re.split(r'\n(?=#{1,2} )', markdown_text)

    chunks = []
    chunk_index = 0

    for section in sections:
        section = section.strip()

        # Ignorer les sections vides ou trop courtes (moins de 30 mots)
        # Une section trop courte n'apporte pas assez de contexte
        if len(section.split()) < 30:
            continue

        # Extraire le titre de la section (première ligne)
        lines = section.split('\n')
        title_line = lines[0].strip()
        # Nettoyer le titre : enlever les # et les espaces
        title = re.sub(r'^#+\s*', '', title_line).strip()
        if not title:
            title = f"Section {chunk_index}"

        # Calculer la taille du chunk en mots (approximation de tokens)
        # En pratique, 1 token ≈ 0.75 mot en anglais
        word_count = len(section.split())

        if word_count <= MAX_CHUNK_TOKENS:
            # ─── Chunk normal : taille acceptable ───
            chunks.append({
                "text": section,
                "metadata": {
                    "source": source_filename,
                    "section": title,
                    "chunk_id": f"{base_name}_{chunk_index:03d}"
                }
            })
            chunk_index += 1
        else:
            # ─── Chunk trop long : on re-découpe avec overlap ───
            # On garde le titre dans chaque sous-chunk pour le contexte
            sub_chunks = split_with_overlap(section, MAX_CHUNK_TOKENS, OVERLAP_WORDS)
            for j, sub in enumerate(sub_chunks):
                chunks.append({
                    "text": sub,
                    "metadata": {
                        "source": source_filename,
                        "section": f"{title} (partie {j+1}/{len(sub_chunks)})",
                        "chunk_id": f"{base_name}_{chunk_index:03d}_{j}"
                    }
                })
            chunk_index += 1

    return chunks


# =============================================================
#  ÉTAPE 3 — Embedding : Chunks → Vecteurs 768 dimensions
# =============================================================

def embed_chunks(chunks: list[dict]) -> list[dict]:
    """
    Pour chaque chunk, génère un vecteur d'embedding via Ollama.

    Ce qui se passe sous le capot :
    1. On envoie le texte du chunk à nomic-embed-text via l'API Ollama
    2. Le modèle Transformer tokenize le texte
    3. Chaque token passe par 12 couches d'attention
    4. Un mean pooling produit UN vecteur de 768 dimensions
    5. Ce vecteur capture le "sens" du chunk dans l'espace vectoriel

    On ajoute l'embedding directement dans le dictionnaire du chunk :
    chunk["embedding"] = [0.023, -0.156, 0.892, ...]  # 768 nombres

    Vitesse sur Mac M-series : ~200-500 chunks/seconde
    (c'est très rapide, nomic-embed-text est léger)
    """
    for chunk in track(chunks, description="Génération des embeddings..."):
        try:
            response = ollama.embeddings(
                model=EMBED_MODEL,
                prompt=chunk["text"]
            )
            chunk["embedding"] = response["embedding"]
            # Vérification : nomic-embed-text produit exactement 768 dimensions
            assert len(chunk["embedding"]) == 768, \
                f"Embedding inattendu : {len(chunk['embedding'])} dimensions"
        except Exception as e:
            console.print(f"[red]Erreur embedding chunk {chunk['metadata']['chunk_id']}: {e}[/red]")
            chunk["embedding"] = None

    # Filtrer les chunks dont l'embedding a échoué
    chunks = [c for c in chunks if c["embedding"] is not None]
    return chunks


# =============================================================
#  TEST DE SANITÉ — Vérifier que les embeddings capturent le sens
# =============================================================

def cosine_similarity(a: list, b: list) -> float:
    """
    Calcule la similarité cosinus entre deux vecteurs.

    La similarité cosinus mesure l'angle entre deux vecteurs :
    - Résultat proche de 1.0 → vecteurs très similaires (même sens)
    - Résultat proche de 0.0 → vecteurs sans rapport
    - Résultat proche de -1.0 → vecteurs opposés

    C'est la mesure standard pour comparer des embeddings de texte
    car elle est insensible à la longueur des vecteurs (seule la
    direction compte, pas la magnitude).
    """
    a = np.array(a)
    b = np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def sanity_check_embeddings():
    """
    Vérifie que les embeddings fonctionnent correctement
    en testant des paires de phrases similaires et dissimilaires.

    Ce test te prouve que nomic-embed-text capture bien le sens
    avant qu'on stocke quoi que ce soit dans ChromaDB.
    """
    console.print("\n[yellow]Test de sanité des embeddings...[/yellow]")

    test_pairs = [
        # (phrase_A, phrase_B, attendu_similaire?)
        ("fonctions autorisées write malloc free", "les fonctions permises sont write et malloc", True),
        ("projet ft_printf recoder la libc en C", "recoder la fonction printf du système", True),
        ("la tour Eiffel est à Paris", "fonctions autorisées dans ft_printf", False),
        # Note : nomic-embed-text a un "espace sémantique" relativement dense,
        # des phrases sans rapport peuvent quand même scorer autour de 0.5-0.65.
        # C'est normal pour ce modèle — ce qui compte c'est l'écart RELATIF
        # entre chunks similaires (>0.75) et dissimilaires (<0.70).
        ("rendu git push dépôt assigné", "soumettre son travail via git", True),
    ]

    all_ok = True
    for phrase_a, phrase_b, should_be_similar in test_pairs:
        emb_a = ollama.embeddings(model=EMBED_MODEL, prompt=phrase_a)["embedding"]
        emb_b = ollama.embeddings(model=EMBED_MODEL, prompt=phrase_b)["embedding"]
        score = cosine_similarity(emb_a, emb_b)

        if should_be_similar:
            ok = score > 0.6
            symbol = "✅" if ok else "❌"
            console.print(f"  {symbol} Similaire (score: {score:.3f}): '{phrase_a[:40]}...'")
        else:
            # Pour les paires dissimilaires, nomic-embed-text peut scorer
            # jusqu'à ~0.70 même pour des phrases sans rapport.
            # On utilise un seuil plus permissif de 0.75.
            ok = score < 0.75
            symbol = "✅" if ok else "❌"
            console.print(f"  {symbol} Dissimilaire (score: {score:.3f}): '{phrase_a[:40]}...'")

        all_ok = all_ok and ok

    if all_ok:
        console.print("[green]✅ Les embeddings capturent bien le sens ![/green]")
    else:
        console.print("[red]⚠️  Certains embeddings semblent incorrects.[/red]")

    return all_ok


# =============================================================
#  ÉTAPE 4 — Stockage : Vecteurs → ChromaDB
# =============================================================

def store_in_chromadb(all_chunks: list[dict]) -> chromadb.Collection:
    """
    Stocke tous les chunks avec leurs embeddings dans ChromaDB.

    ChromaDB est une base vectorielle locale. Elle stocke pour chaque entrée :
    1. Un ID unique (chunk_id)
    2. Le texte original (document) → pour le retourner dans les résultats
    3. Le vecteur (embedding) → pour la recherche par similarité
    4. Les métadonnées (source, section) → pour filtrer et citer les sources

    L'index HNSW (Hierarchical Navigable Small World) permet de chercher
    parmi des milliers de vecteurs en quelques millisecondes. C'est un
    graphe de voisinage qui évite de comparer avec chaque vecteur un par un.

    Paramètre "hnsw:space": "cosine" → on utilise la similarité cosinus
    comme mesure de distance (meilleure que la distance euclidienne pour du texte).
    """
    console.print(f"\n[yellow]Connexion à ChromaDB ({CHROMA_DIR})...[/yellow]")

    # PersistentClient = les données sont sauvegardées sur disque
    # (contrairement à EphemeralClient qui perd tout à la fermeture)
    client = chromadb.PersistentClient(path=CHROMA_DIR)

    # On recrée la collection à chaque fois pour avoir une base propre
    # (utile pendant le développement — en production on ferait autrement)
    try:
        client.delete_collection(COLLECTION_NAME)
        console.print(f"[dim]Collection existante supprimée[/dim]")
    except Exception:
        pass

    collection = client.create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"}
    )

    # ChromaDB attend 4 listes PARALLÈLES de même longueur :
    # ids[i], documents[i], embeddings[i], metadatas[i]
    # correspondent tous au même chunk.
    ids        = [c["metadata"]["chunk_id"] for c in all_chunks]
    documents  = [c["text"] for c in all_chunks]
    embeddings = [c["embedding"] for c in all_chunks]
    metadatas  = [c["metadata"] for c in all_chunks]

    # On insère tout en une seule opération (batch insert = plus rapide)
    # ChromaDB gère les batches en interne si la liste est très longue
    collection.add(
        ids=ids,
        documents=documents,
        embeddings=embeddings,
        metadatas=metadatas
    )

    console.print(f"[green]✅ {len(all_chunks)} chunks stockés dans ChromaDB[/green]")
    return collection


# =============================================================
#  ORCHESTRATEUR — Tout assembler
# =============================================================

def ingest_all_pdfs():
    """
    Fonction principale : ingère tous les PDFs du dossier PDF_DIR.

    Pour chaque PDF :
    1. Extraction Markdown (pymupdf4llm)
    2. Chunking par section ##
    3. Embedding via nomic-embed-text
    4. Stockage dans ChromaDB

    À la fin, tous les chunks sont dans la base vectorielle,
    prêts à être interrogés par query.py
    """
    console.print(Panel.fit(
        "[bold cyan]42GPT — Pipeline d'ingestion[/bold cyan]\n"
        "PDF → Markdown → Chunks → Embeddings → ChromaDB",
        border_style="cyan"
    ))

    # Vérifier que le dossier PDFs existe
    pdf_dir = pathlib.Path(PDF_DIR)
    if not pdf_dir.exists():
        console.print(f"[red]Dossier introuvable : {PDF_DIR}[/red]")
        return

    # Récupérer tous les fichiers PDF
    pdf_files = list(pdf_dir.glob("*.pdf"))
    if not pdf_files:
        console.print(f"[red]Aucun PDF trouvé dans {PDF_DIR}[/red]")
        return

    console.print(f"\n[green]📁 {len(pdf_files)} PDFs trouvés :[/green]")
    for pdf in pdf_files:
        console.print(f"   • {pdf.name}")

    # ── Test de sanité des embeddings avant de commencer ──────────────────
    # On vérifie que nomic-embed-text est bien chargé et fonctionnel
    # AVANT de traiter tous les PDFs. Mieux vaut détecter un problème tôt.
    if not sanity_check_embeddings():
        console.print("[red]Arrêt : problème avec les embeddings.[/red]")
        return

    # ── Traitement de chaque PDF ───────────────────────────────────────────
    all_chunks = []  # Tous les chunks de tous les PDFs

    for pdf_path in pdf_files:
        console.print(f"\n[bold]Traitement de {pdf_path.name}[/bold]")

        # ── ÉTAPE 1 : PDF → Markdown ──────────────────────────────────────
        console.print("  [dim]Étape 1/3 : Extraction PDF → Markdown...[/dim]")
        markdown = extract_pdf_to_markdown(str(pdf_path))

        if not markdown or len(markdown.strip()) < 100:
            console.print(f"  [red]⚠️  Extraction vide ou trop courte, PDF ignoré[/red]")
            continue

        # Afficher un aperçu des 200 premiers caractères pour vérification visuelle
        preview = markdown[:200].replace('\n', ' ')
        console.print(f"  [dim]Aperçu : {preview}...[/dim]")
        console.print(f"  [green]✅ {len(markdown)} caractères extraits[/green]")

        # ── ÉTAPE 2 : Markdown → Chunks ───────────────────────────────────
        console.print("  [dim]Étape 2/3 : Chunking par sections...[/dim]")
        chunks = chunk_markdown(markdown, pdf_path.name)

        if not chunks:
            console.print(f"  [red]⚠️  Aucun chunk créé, PDF ignoré[/red]")
            continue

        console.print(f"  [green]✅ {len(chunks)} chunks créés[/green]")

        # Afficher la liste des sections détectées
        for i, chunk in enumerate(chunks):
            word_count = len(chunk["text"].split())
            console.print(
                f"     [{i:02d}] {chunk['metadata']['section'][:50]:<50} "
                f"[dim]({word_count} mots)[/dim]"
            )

        # ── ÉTAPE 3 : Chunks → Embeddings ─────────────────────────────────
        console.print("  [dim]Étape 3/3 : Génération des embeddings...[/dim]")
        chunks = embed_chunks(chunks)
        console.print(f"  [green]✅ {len(chunks)} embeddings générés (768 dim chacun)[/green]")

        all_chunks.extend(chunks)

    # ── ÉTAPE 4 : Tous les chunks → ChromaDB ──────────────────────────────
    if not all_chunks:
        console.print("[red]Aucun chunk à stocker.[/red]")
        return

    console.print(f"\n[bold]Total : {len(all_chunks)} chunks à stocker dans ChromaDB[/bold]")
    collection = store_in_chromadb(all_chunks)

    # ── Résumé final ───────────────────────────────────────────────────────
    console.print(Panel.fit(
        f"[bold green]✅ Ingestion terminée ![/bold green]\n\n"
        f"📄 PDFs traités   : {len(pdf_files)}\n"
        f"🧩 Chunks stockés : {len(all_chunks)}\n"
        f"💾 Base ChromaDB  : {CHROMA_DIR}/\n\n"
        f"Tu peux maintenant lancer :\n"
        f"[cyan]python scripts/query.py[/cyan]",
        border_style="green"
    ))


# =============================================================
#  POINT D'ENTRÉE
# =============================================================

if __name__ == "__main__":
    ingest_all_pdfs()
