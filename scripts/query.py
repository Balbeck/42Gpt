"""
=============================================================
  42GPT — Script de requête RAG
=============================================================

Ce script interroge la base vectorielle ChromaDB créée par
ingest.py et génère des réponses avec Mistral via Ollama.

Pipeline à chaque question :
  Question → Embedding → ChromaDB search → Prompt → Mistral → Réponse

Usage :
  python scripts/query.py
  → Lance un chat interactif en boucle

  python scripts/query.py --question "Quelles fonctions pour ft_printf ?"
  → Pose une seule question et affiche la réponse

  python scripts/query.py --debug
  → Affiche les chunks récupérés (utile pour débugger le RAG)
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
#  Configuration (doit correspondre à ingest.py)
# ─────────────────────────────────────────────

CHROMA_DIR      = "./chroma_db"
COLLECTION_NAME = "42gpt_docs"
EMBED_MODEL     = "nomic-embed-text"
LLM_MODEL       = "mistral"
N_RESULTS       = 3      # Nombre de chunks récupérés (top-K)
                         # 3 est un bon point de départ :
                         # - assez de contexte pour répondre
                         # - pas trop pour ne pas noyer le LLM

console = Console()


# =============================================================
#  Connexion à ChromaDB
# =============================================================

def load_collection() -> chromadb.Collection:
    """
    Charge la collection ChromaDB créée par ingest.py.

    Si la collection n'existe pas, c'est que ingest.py
    n'a pas encore été lancé.
    """
    try:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        collection = client.get_collection(COLLECTION_NAME)
        count = collection.count()
        console.print(f"[dim]📚 Base chargée : {count} chunks disponibles[/dim]")
        return collection
    except Exception as e:
        console.print(f"[red]Erreur : impossible de charger ChromaDB.[/red]")
        console.print(f"[red]As-tu lancé 'python scripts/ingest.py' d'abord ?[/red]")
        console.print(f"[dim]{e}[/dim]")
        sys.exit(1)


# =============================================================
#  Pipeline de requête
# =============================================================

def query_rag(question: str, collection: chromadb.Collection,
              debug: bool = False) -> str:
    """
    Pipeline RAG complet pour une question.

    Étapes :
    1. Transformer la question en vecteur (embedding)
    2. Chercher les N chunks les plus proches dans ChromaDB
    3. Construire un prompt avec les chunks comme contexte
    4. Envoyer le prompt à Mistral
    5. Retourner la réponse avec les sources

    Le paramètre debug=True affiche les chunks récupérés,
    très utile pour comprendre pourquoi le LLM répond ainsi.
    """

    # ── 1. Embedding de la question ───────────────────────────────────────
    # On transforme la question en vecteur pour pouvoir la comparer
    # aux vecteurs des chunks stockés dans ChromaDB.
    # C'est CRUCIAL que ce soit le même modèle qu'à l'ingestion !
    # (nomic-embed-text ici et dans ingest.py)
    # Si tu changes de modèle d'embedding, il faut RE-ingérer tous les PDFs.
    question_embedding = ollama.embeddings(
        model=EMBED_MODEL,
        prompt=question
    )["embedding"]

    # ── 2. Recherche dans ChromaDB ────────────────────────────────────────
    # ChromaDB calcule la similarité cosinus entre le vecteur de la question
    # et TOUS les vecteurs de la collection, puis retourne les N plus proches.
    # Grâce à l'index HNSW, cette opération prend quelques millisecondes
    # même avec des milliers de chunks.
    results = collection.query(
        query_embeddings=[question_embedding],
        n_results=N_RESULTS,
        include=["documents", "metadatas", "distances"]
        # distances = 1 - similarité_cosinus (0 = identique, 2 = opposé)
    )

    # Extraire les résultats (ChromaDB retourne des listes de listes
    # car on pourrait faire plusieurs requêtes en une fois → [0] = première requête)
    retrieved_docs      = results["documents"][0]      # Les textes des chunks
    retrieved_metadatas = results["metadatas"][0]      # Les métadonnées
    retrieved_distances = results["distances"][0]      # Les distances (0=proche, 2=loin)

    # Convertir la distance en score de similarité (plus lisible)
    # distance = 1 - cosine_similarity  →  cosine_similarity = 1 - distance
    similarity_scores = [1 - d for d in retrieved_distances]

    # ── Mode debug : afficher les chunks récupérés ────────────────────────
    if debug:
        console.print("\n[yellow]── Chunks récupérés (debug) ──[/yellow]")
        for i, (doc, meta, score) in enumerate(
            zip(retrieved_docs, retrieved_metadatas, similarity_scores)
        ):
            console.print(
                f"\n[cyan]Chunk {i+1} | Score: {score:.3f} | "
                f"{meta['source']} > {meta['section']}[/cyan]"
            )
            # Afficher seulement les 300 premiers caractères
            preview = doc[:300].replace('\n', ' ')
            console.print(f"[dim]{preview}...[/dim]")
        console.print()

    # ── 3. Construction du prompt ─────────────────────────────────────────
    # On assemble les chunks récupérés en un seul bloc de contexte.
    # Chaque chunk est séparé par "---" pour que le LLM puisse
    # distinguer les différentes sources.
    context_parts = []
    sources = []

    for i, (doc, meta, score) in enumerate(
        zip(retrieved_docs, retrieved_metadatas, similarity_scores)
    ):
        source_label = f"{meta['source']} > {meta['section']}"
        context_parts.append(f"[Source {i+1}: {source_label}]\n{doc}")
        sources.append(f"• {source_label} (pertinence: {score:.0%})")

    context = "\n\n---\n\n".join(context_parts)

    # Le prompt est la partie la plus importante du RAG.
    # On donne des instructions très précises à Mistral :
    # 1. Son rôle (assistant 42)
    # 2. La contrainte principale (utiliser UNIQUEMENT le contexte)
    # 3. Le comportement en cas d'information manquante (dire qu'on ne sait pas)
    # 4. Le format de réponse (citer les sources)
    #
    # Cette contrainte "UNIQUEMENT" est cruciale contre les hallucinations :
    # sans elle, le LLM mélange ses connaissances générales avec le contexte.
    prompt = f"""Tu es 42GPT, un assistant pédagogique pour les étudiants de l'école 42.

RÈGLES IMPORTANTES :
- Réponds en te basant UNIQUEMENT sur le contexte fourni ci-dessous
- Si l'information demandée n'est PAS dans le contexte, dis-le clairement
- Cite les sources à la fin de ta réponse (numéro de source)
- Sois précis et concis
- Réponds en français

CONTEXTE :
{context}

QUESTION : {question}

RÉPONSE :"""

    # ── 4. Envoi à Mistral ────────────────────────────────────────────────
    # On envoie le prompt complet à Mistral via Ollama.
    # Le LLM reçoit la question + le contexte des chunks pertinents
    # et génère une réponse qui s'appuie sur ce contexte.
    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        # stream=False → on attend la réponse complète
        # (on fera le streaming dans le backend FastAPI plus tard)
        options={
            "temperature": 0.1,  # Faible température = réponses plus déterministes
                                  # et fidèles au contexte (moins de créativité)
            "num_ctx": 4096,     # Fenêtre de contexte (tokens max en entrée)
        }
    )

    answer = response["message"]["content"]

    # ── 5. Assemblage de la réponse finale ────────────────────────────────
    sources_text = "\n".join(sources)
    full_response = f"{answer}\n\n---\n**Sources :**\n{sources_text}"

    return full_response


# =============================================================
#  Mode chat interactif
# =============================================================

def chat_loop(collection: chromadb.Collection, debug: bool = False):
    """
    Lance un chat interactif en boucle dans le terminal.

    L'utilisateur peut poser des questions en continu.
    Tape 'quit', 'exit' ou Ctrl+C pour quitter.
    Tape 'debug' pour activer/désactiver le mode debug.
    """
    console.print(Panel.fit(
        "[bold cyan]42GPT — Chat RAG[/bold cyan]\n"
        f"Modèle : {LLM_MODEL} | Embeddings : {EMBED_MODEL} | "
        f"Top-{N_RESULTS} chunks\n\n"
        "Pose tes questions sur les projets 42 !\n"
        "[dim]Commandes : 'quit' pour quitter, 'debug' pour toggle debug[/dim]",
        border_style="cyan"
    ))

    debug_mode = debug

    while True:
        try:
            # Lire la question de l'utilisateur
            console.print()
            question = console.input("[bold cyan]Toi > [/bold cyan]").strip()

            # Commandes spéciales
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

            # Générer la réponse
            console.print("[dim]Recherche en cours...[/dim]")
            response = query_rag(question, collection, debug=debug_mode)

            # Afficher la réponse avec rendu Markdown
            console.print()
            console.print("[bold green]42GPT >[/bold green]")
            console.print(Markdown(response))

        except KeyboardInterrupt:
            console.print("\n[dim]À bientôt ![/dim]")
            break
        except Exception as e:
            console.print(f"[red]Erreur : {e}[/red]")


# =============================================================
#  POINT D'ENTRÉE
# =============================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="42GPT — Chat RAG")
    parser.add_argument(
        "--question", "-q",
        type=str,
        help="Pose une seule question (sans lancer le chat interactif)"
    )
    parser.add_argument(
        "--debug", "-d",
        action="store_true",
        help="Affiche les chunks récupérés pour chaque question"
    )
    args = parser.parse_args()

    # Charger la collection ChromaDB
    collection = load_collection()

    if args.question:
        # Mode one-shot : une seule question
        console.print(f"\n[cyan]Question : {args.question}[/cyan]\n")
        response = query_rag(args.question, collection, debug=args.debug)
        console.print(Markdown(response))
    else:
        # Mode interactif : chat en boucle
        chat_loop(collection, debug=args.debug)
