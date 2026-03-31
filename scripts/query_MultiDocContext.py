"""
=============================================================
  42GPT — Adaptive Multi-Document Context
=============================================================

Stratégie : le nombre de documents envoyés au LLM s'adapte
automatiquement à la question via un seuil de pertinence.

  - Question précise sur 1 projet  → 1 document complet
  - Question transversale          → plusieurs documents complets
  - Le seuil filtre les docs non pertinents

Pipeline :
  Question
    → Embedding
    → ChromaDB : top chunk de CHAQUE document (1 requête par doc)
    → Score de pertinence par document
    → Filtrage : seulement les docs avec score > RELEVANCE_THRESHOLD
    → Documents retenus assemblés en contexte multi-doc
    → Mistral → Réponse synthétique et sourcée

Comment le score par document est calculé :
  Pour chaque document dans la base, on récupère son chunk
  le plus proche de la question. Ce score max représente
  la pertinence du document entier pour la question.
  Si aucun chunk du document ne dépasse le seuil → doc ignoré.

Paramètre clé : RELEVANCE_THRESHOLD
  0.45 → inclusif, beaucoup de docs (questions larges)
  0.55 → équilibré (recommandé pour démarrer)
  0.65 → strict, seulement les docs très pertinents

Comparaison avec les autres scripts :
  ┌──────────────────────────────────┬──────────────────────────────┐
  │ query.py                         │ Top-3 chunks mixés           │
  ├──────────────────────────────────┼──────────────────────────────┤
  │ query_ParentDocRetriever.py      │ Top-5 sections, 1 doc        │
  ├──────────────────────────────────┼──────────────────────────────┤
  │ query_ProvideAllContextDocument  │ 1 doc entier, fixe           │
  ├──────────────────────────────────┼──────────────────────────────┤
  │ query_MultiDocContext.py         │ N docs entiers, adaptatif ✅ │
  └──────────────────────────────────┴──────────────────────────────┘

Usage :
  python scripts/query_MultiDocContext.py
  python scripts/query_MultiDocContext.py --question "Compare Red Tetris et Camagru"
  python scripts/query_MultiDocContext.py --debug
  python scripts/query_MultiDocContext.py --threshold 0.6
=============================================================
"""

import argparse
import sys
from collections import defaultdict

import chromadb
import ollama
import numpy as np
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.table import Table

# ─────────────────────────────────────────────
#  Configuration
# ─────────────────────────────────────────────

CHROMA_DIR           = "./chroma_db"
COLLECTION_NAME      = "42gpt_docs"
EMBED_MODEL          = "nomic-embed-text"
# LLM_MODEL            = "mistral"
LLM_MODEL            = "llama3.2"

# Seuil de pertinence : un document est inclus si son meilleur
# chunk a une similarité cosinus >= ce seuil avec la question.
# Ajustable via --threshold en ligne de commande.
# RELEVANCE_THRESHOLD  = 0.55
RELEVANCE_THRESHOLD  = 0.60

# Sécurité : même si beaucoup de docs passent le seuil,
# on n'en envoie pas plus de MAX_DOCS pour ne pas dépasser
# la fenêtre de contexte de Mistral.
MAX_DOCS             = 5

# Fenêtre de contexte maximale pour Mistral.
# Avec plusieurs documents, on a besoin du maximum.
NUM_CTX              = 16384

console = Console()


# =============================================================
#  Utilitaires
# =============================================================

def cosine_similarity(a: list, b: list) -> float:
    """Similarité cosinus entre deux vecteurs. Résultat entre -1 et 1."""
    a = np.array(a)
    b = np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def load_collection() -> chromadb.Collection:
    """Charge la collection ChromaDB."""
    try:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        collection = client.get_collection(COLLECTION_NAME)
        count = collection.count()
        console.print(
            f"[dim]📚 Base chargée : {count} chunks | "
            f"Seuil : {RELEVANCE_THRESHOLD} | Max docs : {MAX_DOCS}[/dim]"
        )
        return collection
    except Exception as e:
        console.print("[red]Erreur : impossible de charger ChromaDB.[/red]")
        console.print("[red]Lance d'abord : python scripts/ingest.py[/red]")
        console.print(f"[dim]{e}[/dim]")
        sys.exit(1)


# =============================================================
#  Étape 1 : Scorer chaque document par rapport à la question
# =============================================================

def score_all_documents(question: str,
                        collection: chromadb.Collection,
                        threshold: float,
                        debug: bool = False) -> list[dict]:
    """
    Calcule un score de pertinence pour chaque document de la base,
    puis filtre ceux qui dépassent le seuil.

    Stratégie : pour chaque document, son score = le score max
    parmi tous ses chunks. Autrement dit, si AU MOINS UN chunk
    d'un document est très pertinent, le document entier est inclus.

    Pourquoi le score MAX et pas la moyenne ?
    - La moyenne pénalise les longs documents (ils ont plus de
      chunks hors-sujet qui font baisser la moyenne)
    - Le max capture "ce document contient AU MOINS UNE information
      pertinente" — c'est exactement ce qu'on veut

    Retourne : liste de dicts triée par score décroissant,
               filtrée sur score >= threshold
    [
        {
            "source": "42_Red_Tetris.en.subject.pdf",
            "score": 0.82,
            "best_section": "Introduction",
            "chunks": [...]
        },
        ...
    ]
    """

    # ── 1. Embedding de la question ───────────────────────────────────────
    question_emb = ollama.embeddings(model=EMBED_MODEL, prompt=question)["embedding"]

    # ── 2. Récupérer TOUS les chunks de la base avec leurs embeddings ─────
    # On récupère tout d'un coup pour éviter de faire N requêtes HTTP.
    # Sur une petite base (quelques centaines de chunks), c'est rapide.
    # Sur une grande base (milliers de chunks), on optimiserait autrement.
    all_data = collection.get(
        include=["documents", "embeddings", "metadatas"]
    )

    # ── 3. Grouper les chunks par document source ─────────────────────────
    # On construit un dict : source → liste de chunks
    # Chaque chunk contient son texte, sa section et son embedding
    docs_chunks = defaultdict(list)

    for i in range(len(all_data["ids"])):
        source = all_data["metadatas"][i]["source"]
        docs_chunks[source].append({
            "text"      : all_data["documents"][i],
            "metadata"  : all_data["metadatas"][i],
            "embedding" : all_data["embeddings"][i],
        })

    # ── 4. Scorer chaque document ─────────────────────────────────────────
    # Pour chaque document, on calcule la similarité cosinus entre
    # la question et chacun de ses chunks, puis on garde le score MAX.
    doc_scores = []

    for source, chunks in docs_chunks.items():
        # Calculer le score de chaque chunk
        chunk_scores = []
        for chunk in chunks:
            score = cosine_similarity(question_emb, chunk["embedding"])
            chunk["score"] = score
            chunk_scores.append((score, chunk["metadata"]["section"]))

        # Score du document = score max de ses chunks
        max_score, best_section = max(chunk_scores, key=lambda x: x[0])

        doc_scores.append({
            "source"       : source,
            "score"        : max_score,
            "best_section" : best_section,
            "chunks"       : chunks,        # Tous les chunks du doc (pour assemblage)
        })

    # ── 5. Trier par score décroissant ────────────────────────────────────
    doc_scores.sort(key=lambda x: x["score"], reverse=True)

    # ── 6. Affichage debug : tableau des scores par document ──────────────
    if debug:
        table = Table(title="Scores de pertinence par document", show_lines=True)
        table.add_column("Document", style="cyan", max_width=45)
        table.add_column("Score", justify="right")
        table.add_column("Seuil", justify="center")
        table.add_column("Meilleure section", style="dim", max_width=35)

        for doc in doc_scores:
            included = doc["score"] >= threshold
            score_str = f"{doc['score']:.3f}"
            status    = "✅ inclus" if included else "❌ exclu"
            score_color = "green" if included else "red"
            table.add_row(
                doc["source"],
                f"[{score_color}]{score_str}[/{score_color}]",
                status,
                doc["best_section"][:35]
            )

        console.print(table)

    # ── 7. Filtrer : garder seulement les docs au-dessus du seuil ─────────
    relevant_docs = [d for d in doc_scores if d["score"] >= threshold]

    # Appliquer le plafond MAX_DOCS
    if len(relevant_docs) > MAX_DOCS:
        console.print(
            f"[yellow]⚠️  {len(relevant_docs)} docs pertinents, "
            f"limité à {MAX_DOCS} (fenêtre de contexte)[/yellow]"
        )
        relevant_docs = relevant_docs[:MAX_DOCS]

    return relevant_docs


# =============================================================
#  Étape 2 : Assembler les documents retenus en contexte
# =============================================================

def assemble_documents(relevant_docs: list[dict]) -> tuple[str, int]:
    """
    Réassemble chaque document retenu dans l'ordre original
    de ses sections, puis concatène tous les documents.

    Retourne :
      - context : le texte complet de tous les documents
      - total_tokens : estimation du nombre de tokens
    """
    all_parts = []

    for doc in relevant_docs:
        # Trier les chunks dans l'ordre original du document (par chunk_id)
        sorted_chunks = sorted(
            doc["chunks"],
            key=lambda c: c["metadata"].get("chunk_id", "")
        )

        # Assembler les chunks en texte continu
        doc_text = "\n\n".join(c["text"] for c in sorted_chunks)

        # Encadrer chaque document avec un en-tête clair
        # pour que le LLM sache quelle information vient d'où
        header = (
            f"{'='*60}\n"
            f"DOCUMENT : {doc['source']}\n"
            f"Score de pertinence : {doc['score']:.2f}\n"
            f"{'='*60}"
        )
        all_parts.append(f"{header}\n\n{doc_text}")

    context = "\n\n\n".join(all_parts)
    total_words  = len(context.split())
    total_tokens = int(total_words * 1.3)  # estimation ~1.3 tokens/mot

    return context, total_tokens


# =============================================================
#  Pipeline principal
# =============================================================

def query_multi_doc_context(question: str,
                             collection: chromadb.Collection,
                             threshold: float = RELEVANCE_THRESHOLD,
                             debug: bool = False) -> str:
    """
    Pipeline Adaptive Multi-Document Context complet.

    1. Scorer tous les documents de la base par rapport à la question
    2. Filtrer : garder seulement les docs avec score >= threshold
    3. Assembler les documents retenus dans l'ordre
    4. Construire le prompt adapté (1 doc ou N docs)
    5. Envoyer à Mistral avec fenêtre de contexte maximale
    6. Retourner la réponse + la liste des sources
    """

    # ── Étapes 1 & 2 : scorer et filtrer les documents ────────────────────
    console.print("[dim]Analyse de la pertinence de chaque document...[/dim]")
    relevant_docs = score_all_documents(question, collection, threshold, debug)

    if not relevant_docs:
        # Aucun document ne dépasse le seuil
        # On prend quand même le meilleur pour ne pas laisser l'utilisateur sans réponse
        console.print(
            f"[yellow]Aucun document au-dessus du seuil {threshold}. "
            f"Utilisation du document le plus pertinent disponible.[/yellow]"
        )
        all_scored = score_all_documents(question, collection, threshold=0.0, debug=False)
        relevant_docs = [all_scored[0]] if all_scored else []

    if not relevant_docs:
        return "Aucun document trouvé dans la base. Lance d'abord ingest.py."

    # Affichage de la décision
    sources_selected = [d["source"] for d in relevant_docs]
    if len(relevant_docs) == 1:
        console.print(
            f"[green]📄 1 document pertinent → "
            f"{relevant_docs[0]['source']} "
            f"(score: {relevant_docs[0]['score']:.2f})[/green]"
        )
    else:
        console.print(
            f"[green]📚 {len(relevant_docs)} documents pertinents "
            f"(score ≥ {threshold}) :[/green]"
        )
        for doc in relevant_docs:
            console.print(
                f"   • {doc['source']} [dim](score: {doc['score']:.2f})[/dim]"
            )

    # ── Étape 3 : assembler le contexte ───────────────────────────────────
    context, token_estimate = assemble_documents(relevant_docs)

    if debug:
        console.print(
            f"\n[yellow]── Contexte assemblé ──[/yellow]\n"
            f"  Documents : {len(relevant_docs)}\n"
            f"  Tokens estimés : ~{token_estimate} / {NUM_CTX}"
        )
        if token_estimate > NUM_CTX * 0.85:
            console.print(
                f"  [red]⚠️  Contexte très chargé ({token_estimate}/{NUM_CTX} tokens)[/red]"
            )

    # ── Étape 4 : construire le prompt ────────────────────────────────────
    # Le prompt s'adapte selon qu'on a 1 ou plusieurs documents
    if len(relevant_docs) == 1:
        doc_list_str = f"le document **{relevant_docs[0]['source']}**"
        instruction  = "Réponds en te basant UNIQUEMENT sur ce document."
    else:
        doc_names    = "\n".join(f"  - {d['source']}" for d in relevant_docs)
        doc_list_str = f"les {len(relevant_docs)} documents suivants :\n{doc_names}"
        instruction  = (
            "Synthétise les informations de ces documents pour répondre.\n"
            "Précise quel document contient quelle information."
        )

    prompt = f"""Tu es 42GPT, un assistant pédagogique pour les étudiants de l'école 42.

Tu disposes de {doc_list_str}

RÈGLES :
- {instruction}
- Si une information n'est pas dans les documents fournis, dis-le clairement
- Sois précis, complet et bien structuré
- Réponds en français
- Pour chaque information importante, indique entre parenthèses le document source

CONTEXTE ({len(relevant_docs)} document(s)) :

{context}

QUESTION : {question}

RÉPONSE :"""

    # ── Étape 5 : appel à Mistral ─────────────────────────────────────────
    console.print(
        f"[dim]Envoi à {LLM_MODEL} (~{token_estimate} tokens, "
        f"{len(relevant_docs)} doc(s))...[/dim]"
    )

    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={
            "temperature": 0.1,
            "num_ctx": NUM_CTX,
        }
    )

    answer = response["message"]["content"]

    # ── Étape 6 : assembler la réponse avec les sources ───────────────────
    sources_block = "\n".join(
        f"• {d['source']} (pertinence: {d['score']:.0%})"
        for d in relevant_docs
    )

    full_response = (
        f"{answer}\n\n"
        f"---\n"
        f"**{len(relevant_docs)} document(s) consulté(s) :**\n"
        f"{sources_block}\n"
        f"[dim]~{token_estimate} tokens | seuil: {threshold}[/dim]"
    )

    return full_response


# =============================================================
#  Mode chat interactif
# =============================================================

def chat_loop(collection: chromadb.Collection,
              threshold: float,
              debug: bool = False):
    """Chat interactif avec le Multi-Document Context Adapter."""
    console.print(Panel.fit(
        "[bold cyan]42GPT — Adaptive Multi-Document Context[/bold cyan]\n"
        f"Seuil de pertinence : {threshold} | Max documents : {MAX_DOCS}\n"
        f"Model: [ {LLM_MODEL} ]\n\n"
        "Pose tes questions — le nombre de documents s'adapte automatiquement !\n"
        "[dim]'quit' pour quitter | 'debug' pour toggle debug | "
        "'seuil X.X' pour changer le seuil[/dim]",
        border_style="cyan"
    ))

    debug_mode     = debug
    current_threshold = threshold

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
                console.print(
                    f"[yellow]Debug {'activé' if debug_mode else 'désactivé'}[/yellow]"
                )
                continue
            # Commande pour changer le seuil à la volée
            # ex: "seuil 0.6" ou "seuil 0.45"
            if question.lower().startswith("seuil "):
                try:
                    new_threshold = float(question.split()[1])
                    current_threshold = new_threshold
                    console.print(f"[yellow]Seuil mis à jour : {current_threshold}[/yellow]")
                except (IndexError, ValueError):
                    console.print("[red]Usage : seuil 0.55[/red]")
                continue

            response = query_multi_doc_context(
                question, collection,
                threshold=current_threshold,
                debug=debug_mode
            )

            console.print()
            console.print("[bold green]42GPT >[/bold green]")
            console.print(Markdown(response))

        except KeyboardInterrupt:
            console.print("\n[dim]À bientôt ![/dim]")
            break
        except Exception as e:
            console.print(f"[red]Erreur : {e}[/red]")
            if debug_mode:
                import traceback
                console.print(traceback.format_exc())


# =============================================================
#  Point d'entrée
# =============================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="42GPT — Adaptive Multi-Document Context"
    )
    parser.add_argument("--question", "-q", type=str,
                        help="Pose une seule question")
    parser.add_argument("--debug", "-d", action="store_true",
                        help="Affiche le tableau des scores et les stats")
    parser.add_argument("--threshold", "-t", type=float,
                        default=RELEVANCE_THRESHOLD,
                        help=f"Seuil de pertinence (défaut: {RELEVANCE_THRESHOLD})")
    args = parser.parse_args()

    collection = load_collection()

    if args.question:
        console.print(f"\n[cyan]Question : {args.question}[/cyan]\n")
        response = query_multi_doc_context(
            args.question, collection,
            threshold=args.threshold,
            debug=args.debug
        )
        console.print(Markdown(response))
    else:
        chat_loop(collection, threshold=args.threshold, debug=args.debug)
