"""
=============================================================
  42GPT — Parent Document Retriever
=============================================================

Stratégie : au lieu d'envoyer au LLM le petit chunk qui
matche, on remonte au document PARENT entier, on re-score
toutes ses sections avec la question, et on envoie les
TOP-5 sections les plus pertinentes.

Pipeline :
  Question
    → Embedding
    → ChromaDB : chunk le plus pertinent  (recherche précise)
    → Document parent complet             (contexte riche)
    → Re-score toutes les sections        (filtrage intelligent)
    → Top-5 sections → Mistral → Réponse

Pourquoi c'est mieux que query.py ?
  - La recherche reste précise (petits chunks)
  - Le LLM reçoit un contexte cohérent (sections du même doc)
  - On ne dépasse pas la fenêtre de contexte de Mistral
  - Les réponses sont plus complètes et mieux sourcées

Usage :
  python scripts/query_ParentDocRetriever.py
  python scripts/query_ParentDocRetriever.py --question "C'est quoi Red Tetris ?"
  python scripts/query_ParentDocRetriever.py --debug
=============================================================
"""

import argparse
import sys
import re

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
TOP_SECTIONS    = 5       # Nombre de sections du doc parent à envoyer au LLM
NUM_CTX         = 8192    # Fenêtre de contexte élargie pour Mistral

console = Console()


# =============================================================
#  Utilitaires
# =============================================================

def cosine_similarity(a: list, b: list) -> float:
    """
    Calcule la similarité cosinus entre deux vecteurs.
    Résultat entre -1 et 1 :
      1.0  = vecteurs identiques (même sens)
      0.0  = vecteurs orthogonaux (sans rapport)
     -1.0  = vecteurs opposés
    """
    a = np.array(a)
    b = np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def get_embedding(text: str) -> list:
    """Génère un embedding via Ollama pour un texte donné."""
    return ollama.embeddings(model=EMBED_MODEL, prompt=text)["embedding"]


# =============================================================
#  Chargement ChromaDB
# =============================================================

def load_collection() -> chromadb.Collection:
    """Charge la collection ChromaDB créée par ingest.py."""
    try:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        collection = client.get_collection(COLLECTION_NAME)
        count = collection.count()
        console.print(f"[dim]📚 Base chargée : {count} chunks | "
                      f"Modèle : {LLM_MODEL} | Top-{TOP_SECTIONS} sections[/dim]")
        return collection
    except Exception as e:
        console.print("[red]Erreur : impossible de charger ChromaDB.[/red]")
        console.print("[red]Lance d'abord : python scripts/ingest.py[/red]")
        console.print(f"[dim]{e}[/dim]")
        sys.exit(1)


# =============================================================
#  Étape 1 : Trouver le meilleur chunk et son document parent
# =============================================================

def find_best_parent_doc(question: str,
                         collection: chromadb.Collection,
                         debug: bool = False) -> tuple[str, list[dict]]:
    """
    Cherche le chunk le plus pertinent dans ChromaDB,
    puis récupère TOUS les chunks du même document parent.

    Retourne :
      - parent_source : nom du fichier source (ex: "ft_printf.pdf")
      - parent_chunks : liste de tous les chunks de ce document,
                        chacun avec son texte, ses métadonnées
                        et son score de similarité avec la question

    Pourquoi récupérer tous les chunks du parent ?
    Le meilleur chunk nous dit QUEL document est pertinent.
    Mais la réponse complète peut nécessiter plusieurs sections
    de ce même document. On les récupère tous pour re-scorer.
    """

    # ── 1a. Embedding de la question ──────────────────────────────────────
    question_emb = get_embedding(question)

    # ── 1b. Trouver le chunk le plus pertinent ─────────────────────────────
    # On ne cherche que le TOP-1 : on veut juste identifier
    # QUEL document est le plus pertinent, pas les détails du chunk.
    top1 = collection.query(
        query_embeddings=[question_emb],
        n_results=1,
        include=["metadatas", "distances"]
    )

    best_metadata = top1["metadatas"][0][0]
    best_distance = top1["distances"][0][0]
    best_score    = 1 - best_distance  # distance cosinus → similarité

    parent_source = best_metadata["source"]  # ex: "42_Red_Tetris.en.subject.pdf"

    if debug:
        console.print(f"\n[yellow]── Meilleur chunk trouvé ──[/yellow]")
        console.print(f"  Document : [cyan]{parent_source}[/cyan]")
        console.print(f"  Section  : [cyan]{best_metadata['section']}[/cyan]")
        console.print(f"  Score    : [cyan]{best_score:.3f}[/cyan]")

    # ── 1c. Récupérer TOUS les chunks de ce document parent ────────────────
    # ChromaDB supporte le filtrage par métadonnées avec "where".
    # On filtre sur source = parent_source pour avoir tous les chunks
    # du même document, puis on les re-score avec la question.
    all_results = collection.get(
        where={"source": parent_source},
        include=["documents", "embeddings", "metadatas"]
    )

    # Assembler chaque chunk avec son score de similarité à la question
    parent_chunks = []
    for i in range(len(all_results["ids"])):
        chunk_emb   = all_results["embeddings"][i]
        chunk_text  = all_results["documents"][i]
        chunk_meta  = all_results["metadatas"][i]
        score       = cosine_similarity(question_emb, chunk_emb)

        parent_chunks.append({
            "text"     : chunk_text,
            "metadata" : chunk_meta,
            "score"    : score
        })

    if debug:
        console.print(f"\n[yellow]── Sections du document parent ({len(parent_chunks)} trouvées) ──[/yellow]")
        # Trier par score pour l'affichage debug
        sorted_chunks = sorted(parent_chunks, key=lambda x: x["score"], reverse=True)
        for c in sorted_chunks:
            bar = "█" * int(c["score"] * 20)  # barre visuelle de score
            console.print(
                f"  {c['score']:.3f} {bar:<20} {c['metadata']['section'][:50]}"
            )

    return parent_source, parent_chunks


# =============================================================
#  Étape 2 : Sélectionner les Top-N sections les plus pertinentes
# =============================================================

def select_top_sections(parent_chunks: list[dict],
                        top_n: int = TOP_SECTIONS) -> list[dict]:
    """
    Trie les chunks du document parent par score de pertinence
    et retourne les top_n meilleurs.

    On trie par score décroissant (le plus pertinent en premier)
    puis on prend les top_n premiers.

    Note : on pourrait aussi conserver l'ordre original du document
    après sélection, ce qui rendrait le contexte plus naturel à lire
    pour le LLM. C'est ce qu'on fait ici : sélection par score,
    puis réordonnancement par position dans le document (chunk_id).
    """
    # Trier par score décroissant pour sélectionner les meilleurs
    sorted_by_score = sorted(parent_chunks, key=lambda x: x["score"], reverse=True)

    # Prendre les top_n
    selected = sorted_by_score[:top_n]

    # Réordonner par position dans le document (chunk_id alphabétique/numérique)
    # pour que le contexte envoyé au LLM soit dans l'ordre logique du document
    selected.sort(key=lambda x: x["metadata"].get("chunk_id", ""))

    return selected


# =============================================================
#  Étape 3 : Construire le prompt et interroger Mistral
# =============================================================

def query_parent_doc_retriever(question: str,
                                collection: chromadb.Collection,
                                debug: bool = False) -> str:
    """
    Pipeline Parent Document Retriever complet.

    1. Trouver le meilleur chunk → identifier le document parent
    2. Récupérer toutes les sections du document parent
    3. Re-scorer chaque section avec la question
    4. Sélectionner les Top-5 sections les plus pertinentes
    5. Construire le prompt avec ces sections dans l'ordre du document
    6. Envoyer à Mistral avec une fenêtre de contexte élargie
    7. Retourner la réponse + les sources
    """

    # ── Étapes 1 & 2 : trouver le parent et ses sections ──────────────────
    parent_source, parent_chunks = find_best_parent_doc(question, collection, debug)

    # ── Étape 3 : sélectionner les Top-5 sections ─────────────────────────
    top_sections = select_top_sections(parent_chunks, top_n=TOP_SECTIONS)

    if debug:
        console.print(f"\n[yellow]── Top-{TOP_SECTIONS} sections sélectionnées ──[/yellow]")
        for s in top_sections:
            console.print(
                f"  ✅ [cyan]{s['metadata']['section'][:60]}[/cyan] "
                f"(score: {s['score']:.3f})"
            )

    # ── Étape 4 : construire le contexte ──────────────────────────────────
    # On assemble les sections sélectionnées dans leur ordre document.
    # Chaque section est précédée de son titre pour aider le LLM
    # à comprendre la structure du document.
    context_parts = []
    for section in top_sections:
        section_title = section["metadata"]["section"]
        section_text  = section["text"]
        context_parts.append(f"### {section_title}\n{section_text}")

    context = "\n\n".join(context_parts)

    # ── Étape 5 : construire le prompt ────────────────────────────────────
    # Différence clé avec query.py :
    # - On précise que le contexte vient d'UN SEUL document (cohérence)
    # - On indique le nom du document source dès le début
    # - On demande au LLM de signaler ce qui manque dans les sections fournies
    prompt = f"""Tu es 42GPT, un assistant pédagogique pour les étudiants de l'école 42.

Tu disposes d'extraits du document : **{parent_source}**
Ces extraits sont les {TOP_SECTIONS} sections les plus pertinentes pour répondre à la question.

RÈGLES :
- Réponds en te basant UNIQUEMENT sur les extraits fournis
- Si une information n'est pas dans les extraits, dis-le clairement
- Sois précis, complet, et bien structuré dans ta réponse
- Réponds en français
- Cite la section source entre parenthèses quand tu utilises une information

EXTRAITS DU DOCUMENT "{parent_source}" :

{context}

QUESTION : {question}

RÉPONSE :"""

    # ── Étape 6 : appel à Mistral ─────────────────────────────────────────
    # num_ctx=8192 double la fenêtre de contexte par défaut (4096).
    # Nécessaire pour envoyer 5 sections complètes + le prompt.
    # temperature=0.1 → réponses déterministes, fidèles au contexte.
    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={
            "temperature": 0.1,
            "num_ctx": NUM_CTX,
        }
    )

    answer = response["message"]["content"]

    # ── Étape 7 : assembler la réponse avec les sources ───────────────────
    sources_list = "\n".join([
        f"• {s['metadata']['source']} › {s['metadata']['section']} "
        f"(pertinence: {s['score']:.0%})"
        for s in top_sections
    ])

    full_response = (
        f"{answer}\n\n"
        f"---\n"
        f"**Document consulté :** {parent_source}\n"
        f"**Sections utilisées :**\n{sources_list}"
    )

    return full_response


# =============================================================
#  Mode chat interactif
# =============================================================

def chat_loop(collection: chromadb.Collection, debug: bool = False):
    """
    Chat interactif en boucle avec le Parent Document Retriever.
    Commandes : 'quit' pour quitter, 'debug' pour toggle debug.
    """
    console.print(Panel.fit(
        "[bold cyan]42GPT — Parent Document Retriever[/bold cyan]\n"
        f"Recherche : chunks précis → document parent → top-{TOP_SECTIONS} sections\n\n"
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

            console.print("[dim]Recherche du document parent en cours...[/dim]")
            response = query_parent_doc_retriever(question, collection, debug=debug_mode)

            console.print()
            console.print("[bold green]42GPT >[/bold green]")
            console.print(Markdown(response))

        except KeyboardInterrupt:
            console.print("\n[dim]À bientôt ![/dim]")
            break
        except Exception as e:
            console.print(f"[red]Erreur : {e}[/red]")
            import traceback
            if debug:
                console.print(traceback.format_exc())


# =============================================================
#  Point d'entrée
# =============================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="42GPT — Parent Document Retriever")
    parser.add_argument("--question", "-q", type=str,
                        help="Pose une seule question")
    parser.add_argument("--debug", "-d", action="store_true",
                        help="Affiche le détail du retrieval")
    args = parser.parse_args()

    collection = load_collection()

    if args.question:
        console.print(f"\n[cyan]Question : {args.question}[/cyan]\n")
        response = query_parent_doc_retriever(
            args.question, collection, debug=args.debug
        )
        console.print(Markdown(response))
    else:
        chat_loop(collection, debug=args.debug)
