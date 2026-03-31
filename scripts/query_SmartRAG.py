"""
=============================================================
  42GPT — Smart RAG
=============================================================

Le script le plus avancé : combine toutes les techniques.

  1. QUERY REWRITING  — llama3.2 reformule la question en 3 variantes
  2. RAG FUSION       — recherche avec les 3 variantes, fusion des résultats
  3. MULTI-DOC        — sélection adaptative des documents pertinents
  4. COMPLÉMENT       — si le RAG ne suffit pas, le LLM complète
                        avec ses connaissances (clairement séparé)

Pipeline :

  Question brute : "c koi les trucs pour printf ?"
       │
       ▼
  ┌──────────────────────────────────────────────────┐
  │ ÉTAPE 0 — Query Rewriting (llama3.2)             │
  │ → "Quelles fonctions autorisées dans ft_printf?" │
  │ → "Liste des fonctions permises pour printf"     │
  │ → "Restrictions fonctions projet ft_printf 42"   │
  └──────────────────┬───────────────────────────────┘
                     ▼
  ┌──────────────────────────────────────────────────┐
  │ ÉTAPE 1 — RAG Fusion (ChromaDB x3 requêtes)     │
  │ Fusion + dédoublonnage → score moyen par chunk   │
  └──────────────────┬───────────────────────────────┘
                     ▼
  ┌──────────────────────────────────────────────────┐
  │ ÉTAPE 2 — Multi-Doc Adaptatif (seuil de score)   │
  │ Récupère les documents entiers si pertinents     │
  └──────────────────┬───────────────────────────────┘
                     ▼
  ┌──────────────────────────────────────────────────┐
  │ ÉTAPE 3 — Génération adaptative (llama3.2)       │
  │                                                  │
  │ Score élevé → "Réponds avec les docs seulement"  │
  │ Score moyen → docs + complément clairement séparé│
  │ Score faible → "Docs insuffisants" + complément  │
  └──────────────────────────────────────────────────┘

Usage :
  python scripts/query_SmartRAG.py
  python scripts/query_SmartRAG.py --question "Compare les projets ML"
  python scripts/query_SmartRAG.py --debug
  python scripts/query_SmartRAG.py --threshold 0.5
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

# Deux modèles avec deux rôles différents :
# - REWRITE_MODEL : petit, rapide, reformule la question (~200ms)
# - LLM_MODEL     : plus gros, génère la réponse finale
REWRITE_MODEL        = "llama3.2"
LLM_MODEL            = "mistral"
# LLM_MODEL            = "mistral"

RELEVANCE_THRESHOLD  = 0.60
MAX_DOCS             = 5
NUM_CTX              = 16384
NUM_QUERY_VARIANTS   = 3       # Nombre de variantes de la question à générer

# Seuils pour décider si on complète avec les connaissances du modèle
# Ces seuils sont sur le score MAX du meilleur document retenu
HIGH_CONFIDENCE      = 0.70    # Au-dessus → docs seuls, pas de complément
LOW_CONFIDENCE       = 0.45    # En dessous → docs insuffisants

console = Console()


# =============================================================
#  Utilitaires
# =============================================================

def cosine_similarity(a: list, b: list) -> float:
    """Similarité cosinus entre deux vecteurs."""
    a, b = np.array(a), np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def load_collection() -> chromadb.Collection:
    """Charge la collection ChromaDB."""
    try:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        collection = client.get_collection(COLLECTION_NAME)
        count = collection.count()
        console.print(
            f"[dim]📚 Base : {count} chunks | Rewrite : {REWRITE_MODEL} | "
            f"LLM : {LLM_MODEL} | Seuil : {RELEVANCE_THRESHOLD}[/dim]"
        )
        return collection
    except Exception as e:
        console.print("[red]Lance d'abord : python scripts/ingest.py[/red]")
        sys.exit(1)


# =============================================================
#  ÉTAPE 0 — Query Rewriting : reformuler la question
# =============================================================

def rewrite_query(question: str, debug: bool = False) -> list[str]:
    """
    Utilise llama3.2 pour transformer la question brute de l'utilisateur
    en plusieurs variantes optimisées pour la recherche vectorielle.

    Pourquoi c'est utile ?
    L'utilisateur écrit souvent en langage courant, avec des fautes,
    de l'implicite, du jargon personnel. Le modèle d'embedding
    fonctionne mieux avec des phrases claires et techniques.

    llama3.2 est parfait pour ça :
    - 3B paramètres → très rapide (~200ms)
    - Assez intelligent pour comprendre l'intention
    - Pas besoin qu'il soit parfait, juste meilleur que la question brute

    On génère NUM_QUERY_VARIANTS variantes + on garde l'originale.
    Les variantes couvrent différents angles de la même question,
    ce qui augmente les chances de matcher le bon chunk.
    """

    prompt = f"""Tu es un assistant qui aide à reformuler des questions pour une recherche documentaire.

L'utilisateur pose une question sur les projets de l'école 42 (école d'informatique).

Ta tâche : génère exactement {NUM_QUERY_VARIANTS} reformulations différentes de cette question.
Chaque reformulation doit :
- Être claire, précise, bien orthographiée
- Utiliser un vocabulaire technique/académique
- Couvrir un angle légèrement différent de la même question
- Rester fidèle à l'intention originale

IMPORTANT : retourne UNIQUEMENT les {NUM_QUERY_VARIANTS} reformulations, une par ligne, sans numérotation, sans explication.

Question originale : "{question}"

Reformulations :"""

    response = ollama.chat(
        model=REWRITE_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={
            "temperature": 0.7,   # Un peu de créativité pour varier les reformulations
            "num_ctx": 1024,      # Petite fenêtre, c'est une tâche simple
        }
    )

    raw_output = response["message"]["content"].strip()

    # Parser les variantes (une par ligne, nettoyer les préfixes comme "1." ou "-")
    variants = []
    for line in raw_output.split("\n"):
        line = line.strip()
        # Nettoyer les préfixes courants (1., 2., -, •, *)
        import re
        line = re.sub(r'^[\d]+[\.\)]\s*', '', line)
        line = re.sub(r'^[-•\*]\s*', '', line)
        line = line.strip('"').strip("'").strip()
        if line and len(line) > 10:  # Ignorer les lignes trop courtes/vides
            variants.append(line)

    # Garder exactement NUM_QUERY_VARIANTS variantes
    variants = variants[:NUM_QUERY_VARIANTS]

    # Toujours inclure la question originale en première position
    # Elle peut parfois être plus efficace que les reformulations
    all_queries = [question] + variants

    if debug:
        console.print(f"\n[yellow]── Query Rewriting ({REWRITE_MODEL}) ──[/yellow]")
        console.print(f"  [dim]Originale :[/dim] {question}")
        for i, v in enumerate(variants):
            console.print(f"  [cyan]Variante {i+1} :[/cyan] {v}")

    return all_queries


# =============================================================
#  ÉTAPE 1 — RAG Fusion : recherche multi-query + fusion
# =============================================================

def rag_fusion_search(queries: list[str],
                      collection: chromadb.Collection,
                      debug: bool = False) -> dict:
    """
    Effectue une recherche ChromaDB pour CHAQUE variante de la question,
    puis fusionne les résultats.

    Algorithme de fusion :
    1. Pour chaque query, on récupère le top-10 des chunks
    2. On calcule un score fusionné par chunk :
       - Si un chunk apparaît dans les résultats de PLUSIEURS queries,
         son score augmente (il est pertinent sous plusieurs angles)
       - On utilise le Reciprocal Rank Fusion (RRF) :
         score_rrf = Σ 1 / (k + rang)  pour chaque query où le chunk apparaît
         où k=60 est une constante de lissage
    3. On trie par score RRF décroissant

    Pourquoi RRF et pas la moyenne des similarités cosinus ?
    RRF est plus robuste car il est basé sur les rangs (positions)
    plutôt que sur les scores bruts. Deux modèles d'embedding
    peuvent avoir des échelles de scores très différentes —
    RRF normalise tout ça en ne regardant que "qui est 1er, 2ème, 3ème".

    Retourne un dict avec :
    - "chunks" : liste de chunks fusionnés triés par pertinence
    - "doc_scores" : score max par document source
    """
    K = 60  # Constante RRF (standard dans la littérature)
    TOP_PER_QUERY = 10  # Nombre de résultats par query

    # ── 1. Recherche pour chaque variante de la question ──────────────────
    all_query_results = []

    for query in queries:
        query_emb = ollama.embeddings(model=EMBED_MODEL, prompt=query)["embedding"]

        results = collection.query(
            query_embeddings=[query_emb],
            n_results=TOP_PER_QUERY,
            include=["documents", "metadatas", "distances"]
        )

        # Assembler les résultats de cette query
        for rank, (doc_id, doc, meta, dist) in enumerate(zip(
            results["ids"][0],
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0]
        )):
            all_query_results.append({
                "chunk_id" : doc_id,
                "text"     : doc,
                "metadata" : meta,
                "distance" : dist,
                "cosine"   : 1 - dist,
                "rank"     : rank,
                "query"    : query,
            })

    # ── 2. Fusion par Reciprocal Rank Fusion (RRF) ────────────────────────
    # On regroupe par chunk_id et on additionne les scores RRF
    rrf_scores = defaultdict(float)
    chunk_data = {}  # Pour stocker les données du chunk (texte, metadata)
    chunk_cosines = defaultdict(list)  # Tous les scores cosinus par chunk

    for result in all_query_results:
        cid = result["chunk_id"]
        rrf_scores[cid] += 1.0 / (K + result["rank"])
        chunk_data[cid] = {
            "text": result["text"],
            "metadata": result["metadata"],
        }
        chunk_cosines[cid].append(result["cosine"])

    # ── 3. Assembler les résultats fusionnés ──────────────────────────────
    fused_chunks = []
    for cid, rrf_score in rrf_scores.items():
        avg_cosine = np.mean(chunk_cosines[cid])
        max_cosine = max(chunk_cosines[cid])
        appearances = len(chunk_cosines[cid])

        fused_chunks.append({
            "chunk_id"    : cid,
            "text"        : chunk_data[cid]["text"],
            "metadata"    : chunk_data[cid]["metadata"],
            "rrf_score"   : rrf_score,
            "avg_cosine"  : avg_cosine,
            "max_cosine"  : max_cosine,
            "appearances" : appearances,  # Dans combien de queries ce chunk apparaît
        })

    # Trier par score RRF décroissant
    fused_chunks.sort(key=lambda x: x["rrf_score"], reverse=True)

    # ── 4. Calculer le score par document source ──────────────────────────
    doc_scores = defaultdict(float)
    for chunk in fused_chunks:
        source = chunk["metadata"]["source"]
        doc_scores[source] = max(doc_scores[source], chunk["max_cosine"])

    if debug:
        console.print(f"\n[yellow]── RAG Fusion ({len(queries)} queries) ──[/yellow]")
        console.print(f"  Chunks uniques trouvés : {len(fused_chunks)}")
        console.print(f"\n  [dim]Top-5 chunks après fusion :[/dim]")
        for i, c in enumerate(fused_chunks[:5]):
            console.print(
                f"    {i+1}. RRF={c['rrf_score']:.4f} | "
                f"cos={c['max_cosine']:.3f} | "
                f"×{c['appearances']} queries | "
                f"{c['metadata']['source'][:25]} > {c['metadata']['section'][:25]}"
            )

    return {
        "chunks": fused_chunks,
        "doc_scores": dict(doc_scores),
    }


# =============================================================
#  ÉTAPE 2 — Multi-Doc Adaptatif
# =============================================================

def retrieve_relevant_documents(fusion_results: dict,
                                 collection: chromadb.Collection,
                                 threshold: float,
                                 debug: bool = False) -> tuple[list[dict], float]:
    """
    À partir des scores par document, sélectionne les documents
    pertinents et récupère leur contenu complet.

    Retourne :
    - relevant_docs : liste de documents avec leur contenu complet
    - confidence : score de confiance global (score max du meilleur doc)
    """
    doc_scores = fusion_results["doc_scores"]

    # Trier les documents par score décroissant
    sorted_docs = sorted(doc_scores.items(), key=lambda x: x[1], reverse=True)

    # Score de confiance = score du meilleur document
    confidence = sorted_docs[0][1] if sorted_docs else 0.0

    # Filtrer par seuil
    selected_sources = [
        (source, score) for source, score in sorted_docs
        if score >= threshold
    ]

    # Si rien ne passe le seuil, prendre au moins le meilleur
    if not selected_sources and sorted_docs:
        selected_sources = [sorted_docs[0]]

    # Limiter à MAX_DOCS
    selected_sources = selected_sources[:MAX_DOCS]

    if debug:
        table = Table(title="Sélection des documents", show_lines=True)
        table.add_column("Document", style="cyan", max_width=45)
        table.add_column("Score", justify="right")
        table.add_column("Statut", justify="center")

        for source, score in sorted_docs:
            included = score >= threshold
            color = "green" if included else "red"
            status = "✅ inclus" if included else "❌ exclu"
            table.add_row(source, f"[{color}]{score:.3f}[/{color}]", status)

        console.print(table)
        console.print(f"  Confiance globale : [bold]{confidence:.3f}[/bold]")

    # Récupérer le contenu complet de chaque document sélectionné
    relevant_docs = []
    for source, score in selected_sources:
        all_chunks = collection.get(
            where={"source": source},
            include=["documents", "metadatas"]
        )

        # Réassembler dans l'ordre original (par chunk_id)
        ordered = sorted(
            zip(all_chunks["documents"], all_chunks["metadatas"]),
            key=lambda x: x[1].get("chunk_id", "")
        )

        full_text = "\n\n".join(doc for doc, _ in ordered)
        relevant_docs.append({
            "source": source,
            "score": score,
            "text": full_text,
        })

    return relevant_docs, confidence


# =============================================================
#  ÉTAPE 3 — Génération adaptative (docs + complément conditionnel)
# =============================================================

def generate_response(question: str,
                      original_question: str,
                      relevant_docs: list[dict],
                      confidence: float,
                      debug: bool = False) -> str:
    """
    Génère la réponse finale en adaptant le prompt selon la confiance.

    3 modes :
    - HAUTE confiance (>= 0.70) : uniquement les documents, pas de complément
    - MOYENNE confiance (0.45-0.70) : documents + complément séparé
    - BASSE confiance (< 0.45) : avertissement + complément principalement

    Le complément est TOUJOURS clairement séparé visuellement
    pour que l'utilisateur sache ce qui vient des docs vs du modèle.
    """

    # ── Assembler le contexte documentaire ────────────────────────────────
    context_parts = []
    for doc in relevant_docs:
        header = f"{'='*50}\nDOCUMENT : {doc['source']} (score: {doc['score']:.2f})\n{'='*50}"
        context_parts.append(f"{header}\n\n{doc['text']}")

    context = "\n\n\n".join(context_parts)

    word_count = len(context.split())
    token_estimate = int(word_count * 1.3)

    # ── Construire le prompt selon le niveau de confiance ──────────────────
    if confidence >= HIGH_CONFIDENCE:
        # ── MODE HAUTE CONFIANCE ──────────────────────────────────────────
        # Les documents répondent bien → pas de complément
        mode_label = "HAUTE CONFIANCE"
        mode_color = "green"

        prompt = f"""Tu es 42GPT, un assistant pédagogique pour les étudiants de l'école 42.

Tu disposes de {len(relevant_docs)} document(s) qui contiennent les informations nécessaires.

RÈGLES STRICTES :
- Réponds en te basant UNIQUEMENT sur les documents fournis
- Ne complète PAS avec tes connaissances générales
- Si une info n'est dans aucun document, dis-le
- Cite le document source entre parenthèses pour chaque information
- Réponds en français, sois précis et structuré

DOCUMENTS :

{context}

QUESTION : {question}

RÉPONSE :"""

    elif confidence >= LOW_CONFIDENCE:
        # ── MODE CONFIANCE MOYENNE ────────────────────────────────────────
        # Les documents répondent partiellement → complément autorisé
        mode_label = "CONFIANCE MOYENNE"
        mode_color = "yellow"

        prompt = f"""Tu es 42GPT, un assistant pédagogique pour les étudiants de l'école 42.

Tu disposes de {len(relevant_docs)} document(s) qui contiennent des informations partiellement pertinentes.

STRUCTURE OBLIGATOIRE de ta réponse :

**📄 D'après les documents de 42 :**
[Ici, réponds UNIQUEMENT avec ce qui est dans les documents.
 Cite le document source entre parenthèses.
 Si les documents ne répondent que partiellement, dis-le.]

**💡 Complément de connaissances générales :**
[Ici, tu peux compléter avec tes connaissances générales
 pour enrichir la réponse. Précise clairement que ces infos
 ne viennent PAS des documents 42 mais de tes connaissances.
 Si tu n'as rien d'utile à ajouter, ne mets rien.]

IMPORTANT : ne mélange JAMAIS les deux sections.
Ce qui vient des documents = section 1. Ce qui vient de toi = section 2.

DOCUMENTS :

{context}

QUESTION : {question}

RÉPONSE :"""

    else:
        # ── MODE BASSE CONFIANCE ──────────────────────────────────────────
        # Les documents ne répondent pas bien → complément principal
        mode_label = "BASSE CONFIANCE"
        mode_color = "red"

        prompt = f"""Tu es 42GPT, un assistant pédagogique pour les étudiants de l'école 42.

Les documents disponibles ne semblent pas contenir d'information directement pertinente pour cette question. Tu as quand même accès à {len(relevant_docs)} document(s) qui pourraient contenir des informations indirectement liées.

STRUCTURE OBLIGATOIRE de ta réponse :

**⚠️ Information importante :**
Les documents de la base 42GPT ne contiennent pas de réponse directe à cette question.

**📄 Informations trouvées dans les documents (si pertinentes) :**
[Mentionne toute information même indirectement liée.
 Si vraiment rien n'est pertinent, dis-le.]

**💡 Réponse basée sur les connaissances générales :**
[Réponds du mieux que tu peux avec tes connaissances.
 Précise clairement que ce sont des connaissances générales,
 pas des informations officielles de 42.]

DOCUMENTS :

{context}

QUESTION : {question}

RÉPONSE :"""

    if debug:
        console.print(
            f"\n[yellow]── Mode de génération ──[/yellow]\n"
            f"  Confiance : [{mode_color}]{confidence:.3f} → {mode_label}[/{mode_color}]\n"
            f"  Seuils : haute ≥ {HIGH_CONFIDENCE} | basse < {LOW_CONFIDENCE}\n"
            f"  Tokens contexte : ~{token_estimate}"
        )

    # ── Appel au LLM principal ────────────────────────────────────────────
    console.print(
        f"[dim]Génération [{mode_label}] → {LLM_MODEL} "
        f"(~{token_estimate} tokens, {len(relevant_docs)} doc(s))...[/dim]"
    )

    response = ollama.chat(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={
            "temperature": 0.1 if confidence >= HIGH_CONFIDENCE else 0.3,
            "num_ctx": NUM_CTX,
        }
    )

    answer = response["message"]["content"]

    # ── Assembler la réponse finale avec métadonnées ──────────────────────
    sources_block = "\n".join(
        f"• {d['source']} (pertinence: {d['score']:.0%})"
        for d in relevant_docs
    )

    full_response = (
        f"{answer}\n\n"
        f"---\n"
        f"**Mode :** {mode_label} (confiance: {confidence:.2f})\n"
        f"**{len(relevant_docs)} document(s) consulté(s) :**\n"
        f"{sources_block}"
    )

    return full_response


# =============================================================
#  Pipeline complet
# =============================================================

def query_smart_rag(question: str,
                    collection: chromadb.Collection,
                    threshold: float = RELEVANCE_THRESHOLD,
                    debug: bool = False) -> str:
    """
    Pipeline Smart RAG complet :
    Query Rewriting → RAG Fusion → Multi-Doc → Génération adaptative
    """

    # ── ÉTAPE 0 : Query Rewriting ─────────────────────────────────────────
    console.print("[dim]Reformulation de la question...[/dim]")
    query_variants = rewrite_query(question, debug)

    # ── ÉTAPE 1 : RAG Fusion ──────────────────────────────────────────────
    console.print("[dim]Recherche multi-query + fusion...[/dim]")
    fusion_results = rag_fusion_search(query_variants, collection, debug)

    # ── ÉTAPE 2 : Multi-Doc Adaptatif ─────────────────────────────────────
    relevant_docs, confidence = retrieve_relevant_documents(
        fusion_results, collection, threshold, debug
    )

    # ── ÉTAPE 3 : Génération adaptative ───────────────────────────────────
    response = generate_response(
        question=question,
        original_question=question,
        relevant_docs=relevant_docs,
        confidence=confidence,
        debug=debug
    )

    return response


# =============================================================
#  Mode chat interactif
# =============================================================

def chat_loop(collection: chromadb.Collection,
              threshold: float,
              debug: bool = False):
    """Chat interactif Smart RAG."""
    console.print(Panel.fit(
        "[bold cyan]42GPT — Smart RAG[/bold cyan]\n"
        f"Query Rewriting ({REWRITE_MODEL}) → RAG Fusion → "
        f"Multi-Doc → Génération adaptative ({LLM_MODEL})\n\n"
        "Le système reformule ta question, cherche intelligemment,\n"
        "et complète avec ses connaissances si les docs ne suffisent pas.\n\n"
        "[dim]'quit' quitter | 'debug' toggle | 'seuil X.X' changer seuil[/dim]",
        border_style="cyan"
    ))

    debug_mode = debug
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
                console.print(f"[yellow]Debug {'activé' if debug_mode else 'désactivé'}[/yellow]")
                continue
            if question.lower().startswith("seuil "):
                try:
                    current_threshold = float(question.split()[1])
                    console.print(f"[yellow]Seuil : {current_threshold}[/yellow]")
                except (IndexError, ValueError):
                    console.print("[red]Usage : seuil 0.55[/red]")
                continue

            response = query_smart_rag(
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
    parser = argparse.ArgumentParser(description="42GPT — Smart RAG")
    parser.add_argument("--question", "-q", type=str)
    parser.add_argument("--debug", "-d", action="store_true")
    parser.add_argument("--threshold", "-t", type=float, default=RELEVANCE_THRESHOLD)
    args = parser.parse_args()

    collection = load_collection()

    if args.question:
        console.print(f"\n[cyan]Question : {args.question}[/cyan]\n")
        response = query_smart_rag(
            args.question, collection,
            threshold=args.threshold, debug=args.debug
        )
        console.print(Markdown(response))
    else:
        chat_loop(collection, threshold=args.threshold, debug=args.debug)
