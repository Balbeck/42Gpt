"""
=============================================================
  42GPT — Full Document Context Provider
=============================================================

Stratégie : on envoie l'INTÉGRALITÉ du document parent
au LLM. Pas de filtrage, pas de sélection de sections —
tout le document, du début à la fin.

Pipeline :
  Question
    → Embedding
    → ChromaDB : chunk le plus pertinent → document parent identifié
    → TOUS les chunks du document, réassemblés dans l'ordre
    → Document complet → Mistral → Réponse

Quand utiliser ce script vs les autres ?
  ┌─────────────────────────────┬──────────────────────────────────────┐
  │ query.py                    │ Top-3 chunks de docs différents      │
  │                             │ → Bonne pour questions transversales  │
  ├─────────────────────────────┼──────────────────────────────────────┤
  │ query_ParentDocRetriever.py │ Top-5 sections du doc parent         │
  │                             │ → Bon compromis précision/contexte   │
  ├─────────────────────────────┼──────────────────────────────────────┤
  │ query_ProvideAllContext      │ Document entier                      │
  │ Document.py (CE SCRIPT)     │ → Maximum de contexte, zéro perte    │
  │                             │ → Peut dépasser la fenêtre de Mistral │
  └─────────────────────────────┴──────────────────────────────────────┘

Avantages :
  ✅ Le LLM a absolument tout le contexte
  ✅ Impossible de rater une information
  ✅ Idéal pour des questions complexes sur un projet

Inconvénients :
  ⚠️  Peut dépasser la fenêtre de contexte de Mistral 7B
      (on utilise num_ctx=16384, le maximum raisonnable)
  ⚠️  Plus lent (plus de tokens à traiter)
  ⚠️  Si le document est très long, Mistral peut "oublier"
      les informations du début (problème du "Lost in the Middle")

Usage :
  python scripts/query_ProvideAllContextDocument.py
  python scripts/query_ProvideAllContextDocument.py --question "Explique tout le projet Red Tetris"
  python scripts/query_ProvideAllContextDocument.py --debug
=============================================================
"""

import argparse
import sys

import chromadb
import ollama
import numpy as np
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown

# ─────────────────────────────────────────────
#  Configuration
# ─────────────────────────────────────────────

CHROMA_DIR      = "./chroma_db"
COLLECTION_NAME = "42gpt_docs"
EMBED_MODEL     = "nomic-embed-text"
LLM_MODEL       = "mistral"

# On pousse la fenêtre de contexte au maximum pour Mistral 7B.
# 16384 tokens = environ 12 000 mots = un document de ~20 pages.
# Si le document est plus long, Mistral tronquera silencieusement.
NUM_CTX = 16384

console = Console()


# =============================================================
#  Connexion à ChromaDB
# =============================================================

def load_collection() -> chromadb.Collection:
    """Charge la collection ChromaDB créée par ingest.py."""
    try:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        collection = client.get_collection(COLLECTION_NAME)
        count = collection.count()
        console.print(f"[dim]📚 Base chargée : {count} chunks | "
                      f"Modèle : {LLM_MODEL} | Contexte max : {NUM_CTX} tokens[/dim]")
        return collection
    except Exception as e:
        console.print("[red]Erreur : impossible de charger ChromaDB.[/red]")
        console.print("[red]Lance d'abord : python scripts/ingest.py[/red]")
        console.print(f"[dim]{e}[/dim]")
        sys.exit(1)


# =============================================================
#  Pipeline principal
# =============================================================

def query_full_document(question: str,
                        collection: chromadb.Collection,
                        debug: bool = False) -> str:
    """
    Pipeline Full Document Context :

    1. Embedding de la question
    2. ChromaDB → top-1 chunk pour identifier le document parent
    3. Récupérer TOUS les chunks de ce document
    4. Les réassembler dans l'ordre original (par chunk_id)
    5. Envoyer le document complet à Mistral
    6. Retourner la réponse
    """

    # ── 1. Embedding de la question ───────────────────────────────────────
    question_emb = ollama.embeddings(
        model=EMBED_MODEL,
        prompt=question
    )["embedding"]

    # ── 2. Trouver le document le plus pertinent (top-1) ──────────────────
    # On ne prend que le premier résultat : on veut juste savoir
    # QUEL document consulter, pas les détails du chunk.
    top1 = collection.query(
        query_embeddings=[question_emb],
        n_results=1,
        include=["metadatas", "distances"]
    )

    best_metadata = top1["metadatas"][0][0]
    best_distance = top1["distances"][0][0]
    best_score    = 1 - best_distance
    parent_source = best_metadata["source"]

    if debug:
        console.print(f"\n[yellow]── Document identifié ──[/yellow]")
        console.print(f"  Source  : [cyan]{parent_source}[/cyan]")
        console.print(f"  Section : [cyan]{best_metadata['section']}[/cyan]")
        console.print(f"  Score   : [cyan]{best_score:.3f}[/cyan]")

    # ── 3. Récupérer TOUS les chunks du document parent ───────────────────
    # On filtre ChromaDB sur source = parent_source.
    # Cela nous donne tous les morceaux de ce document,
    # dans un ordre non garanti (ChromaDB ne garantit pas l'ordre).
    all_chunks = collection.get(
        where={"source": parent_source},
        include=["documents", "metadatas"]
    )

    total_chunks = len(all_chunks["ids"])

    if debug:
        console.print(f"\n[yellow]── Chunks récupérés : {total_chunks} ──[/yellow]")
        for i in range(total_chunks):
            meta = all_chunks["metadatas"][i]
            word_count = len(all_chunks["documents"][i].split())
            console.print(
                f"  [{meta.get('chunk_id', '?')}] "
                f"{meta['section'][:50]:<50} "
                f"[dim]({word_count} mots)[/dim]"
            )

    # ── 4. Réassembler dans l'ordre original du document ──────────────────
    # Les chunk_ids ont le format "nom_doc_000", "nom_doc_001", etc.
    # En triant alphabétiquement par chunk_id on retrouve l'ordre original.
    # C'est important : envoyer les sections dans le désordre perturbe le LLM.
    chunks_with_meta = list(zip(
        all_chunks["ids"],
        all_chunks["documents"],
        all_chunks["metadatas"]
    ))
    chunks_with_meta.sort(key=lambda x: x[2].get("chunk_id", x[0]))

    # Assembler tout le document en un seul bloc de texte
    # On ajoute les titres de section comme séparateurs visuels
    # pour que le LLM puisse se repérer dans le document
    document_parts = []
    for chunk_id, doc_text, meta in chunks_with_meta:
        document_parts.append(doc_text)

    full_document = "\n\n".join(document_parts)

    # Statistiques pour l'affichage
    word_count  = len(full_document.split())
    token_estimate = int(word_count * 1.3)  # ~1.3 tokens par mot en anglais

    if debug:
        console.print(f"\n[yellow]── Document assemblé ──[/yellow]")
        console.print(f"  Mots    : {word_count}")
        console.print(f"  Tokens  : ~{token_estimate} (estimation)")
        console.print(f"  Limite  : {NUM_CTX} tokens")
        if token_estimate > NUM_CTX * 0.8:
            console.print(
                f"  [yellow]⚠️  Document long : "
                f"{token_estimate}/{NUM_CTX} tokens estimés[/yellow]"
            )
        else:
            console.print(f"  [green]✅ Taille OK[/green]")

    # ── 5. Construire le prompt avec le document entier ───────────────────
    # Note sur le prompt :
    # On précise explicitement que c'est le DOCUMENT COMPLET,
    # pas un extrait. Ça aide le LLM à comprendre qu'il a tout
    # le contexte disponible et qu'il ne doit pas supposer
    # qu'il manque des informations.
    prompt = f"""Tu es 42GPT, un assistant pédagogique pour les étudiants de l'école 42.

Tu disposes du DOCUMENT COMPLET : **{parent_source}**
Ce document t'est fourni dans son intégralité — tu as accès à toutes ses informations.

RÈGLES :
- Réponds en te basant UNIQUEMENT sur ce document
- Tu as tout le document : si une information n'y est pas, elle n'existe pas
- Sois précis, complet et bien structuré dans ta réponse
- Réponds en français
- Si la question porte sur des détails techniques (fonctions, règles, barème), sois exhaustif

DOCUMENT COMPLET "{parent_source}" :

{full_document}

QUESTION : {question}

RÉPONSE :"""

    # ── 6. Appel à Mistral avec contexte maximal ──────────────────────────
    console.print(
        f"[dim]Envoi du document complet à Mistral "
        f"(~{token_estimate} tokens, fenêtre : {NUM_CTX})...[/dim]"
    )

    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={
            "temperature": 0.1,   # Déterministe, fidèle au document
            "num_ctx": NUM_CTX,   # Fenêtre maximale
        }
    )

    answer = response["message"]["content"]

    # ── 7. Réponse finale avec métadonnées ────────────────────────────────
    full_response = (
        f"{answer}\n\n"
        f"---\n"
        f"**Document consulté :** {parent_source} "
        f"({total_chunks} sections, ~{token_estimate} tokens)"
    )

    return full_response


# =============================================================
#  Mode chat interactif
# =============================================================

def chat_loop(collection: chromadb.Collection, debug: bool = False):
    """Chat interactif en boucle avec le Full Document Provider."""
    console.print(Panel.fit(
        "[bold cyan]42GPT — Full Document Context Provider[/bold cyan]\n"
        "Stratégie : document entier envoyé au LLM\n\n"
        "Pose tes questions sur les projets 42 !\n"
        "[dim]Commandes : 'quit' pour quitter, 'debug' pour toggle debug[/dim]",
        border_style="cyan"
    ))

    debug_mode = debug

    while True:
        try:
            console.print()
            question = console.input("[bold cyan]Toi > [/bold cyan]").strip()

            if not question:
                continue
            if question.lower() in ("quit", "exit", "bye", "/bye"):
                console.print("[dim]À bientôt ![/dim]")
                break
            if question.lower() == "debug":
                debug_mode = not debug_mode
                status = "activé" if debug_mode else "désactivé"
                console.print(f"[yellow]Mode debug {status}[/yellow]")
                continue

            response = query_full_document(question, collection, debug=debug_mode)

            console.print()
            console.print("[bold green]42GPT >[/bold green]")
            console.print(Markdown(response))

        except KeyboardInterrupt:
            console.print("\n[dim]À bientôt ![/dim]")
            break
        except Exception as e:
            console.print(f"[red]Erreur : {e}[/red]")
            if debug:
                import traceback
                console.print(traceback.format_exc())


# =============================================================
#  Point d'entrée
# =============================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="42GPT — Full Document Context Provider"
    )
    parser.add_argument("--question", "-q", type=str,
                        help="Pose une seule question")
    parser.add_argument("--debug", "-d", action="store_true",
                        help="Affiche le détail du retrieval et les stats du document")
    args = parser.parse_args()

    collection = load_collection()

    if args.question:
        console.print(f"\n[cyan]Question : {args.question}[/cyan]\n")
        response = query_full_document(
            args.question, collection, debug=args.debug
        )
        console.print(Markdown(response))
    else:
        chat_loop(collection, debug=args.debug)
