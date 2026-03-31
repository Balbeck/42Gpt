# Phase 1 — Pipeline d'ingestion : Plan détaillé

## Vue d'ensemble : ce qu'on va construire

On va créer un script Python qui prend des PDFs de sujets 42 en entrée et produit une base de données vectorielle interrogeable en sortie. C'est le **cœur du RAG** : sans cette pipeline, le LLM n'a aucun document à consulter.

```
  ENTRÉE                        SORTIE
  ──────                        ──────
  📄 ft_printf.pdf              ┌─────────────────────────────┐
  📄 minishell.pdf         →    │       ChromaDB              │
  📄 philosophers.pdf           │  (base vectorielle locale)  │
  📄 ...                        │  Chunks + Vecteurs + Méta   │
                                └─────────────────────────────┘
```

Le script fait 4 étapes séquentielles. Chacune transforme les données d'un format à un autre. Voici le flux complet :

```
PDF (binaire)
 │
 │  Étape 1 : Extraction
 ▼
Markdown (texte structuré)
 │
 │  Étape 2 : Chunking
 ▼
Liste de chunks (morceaux de texte + métadonnées)
 │
 │  Étape 3 : Embedding
 ▼
Liste de vecteurs (768 nombres par chunk)
 │
 │  Étape 4 : Stockage
 ▼
ChromaDB (base vectorielle prête à être interrogée)
```

---

## Structure du projet 

```
42gpt/
├── data/
│   └── pdfs/                  ← Tu mets tes sujets PDF ici
│       ├── ft_printf.pdf
│       ├── minishell.pdf
│       └── ...
├── scripts/
│   ├── ingest.py              ← Le script principal de la pipeline
│   └── query.py               ← Le script pour tester des questions (Étape 5)
├── chroma_db/                 ← Créé automatiquement par ChromaDB
├── requirements.txt           ← Les dépendances Python
└── README.md
```

---

## Les dépendances

```
pymupdf4llm     → Extraction PDF → Markdown (meilleur que PyPDF2, PDFMiner, etc.)
langchain        → Framework d'orchestration RAG
langchain-community → Connecteurs LangChain (Ollama, ChromaDB, etc.)
chromadb         → Base de données vectorielle locale
ollama           → Client Python pour communiquer avec le serveur Ollama
```

On les installera avec :
```bash
pip install pymupdf4llm langchain langchain-community chromadb ollama
```

---

## ÉTAPE 1 — Extraction : PDF → Markdown

### Ce qu'on fait
On prend chaque fichier PDF et on le convertit en texte Markdown propre, avec la structure préservée (titres, listes, gras, etc.).

### Pourquoi Markdown et pas du texte brut ?
Un PDF est un format de **présentation visuelle** — il contient des positions en pixels, des polices, des tailles. Il ne contient PAS de structure logique (pas de "ceci est un titre", "ceci est un paragraphe"). Quand tu extrais du texte brut d'un PDF, tu obtiens un flux de caractères sans aucune hiérarchie.

Le Markdown, en revanche, préserve la structure :
```
Texte brut extrait :                    Markdown extrait :
─────────────────────                   ─────────────────────
Introduction                            ## Introduction
Le projet ft_printf                     Le projet ft_printf consiste
consiste à recoder la                   à recoder la fonction **printf**.
fonction printf.
                                        ## Fonctions autorisées
Fonctions autorisées                    - write
write                                   - malloc
malloc                                  - free
free
```

Le Markdown nous donne des **signaux de découpe** (`##`) qui sont exactement ce dont on a besoin pour l'Étape 2.

### Pourquoi pymupdf4llm ?

Il existe des dizaines de librairies pour lire des PDFs en Python. Voici pourquoi on choisit celle-ci :

| Librairie | Qualité Markdown | Gère les tableaux | Vitesse |
|-----------|-----------------|-------------------|---------|
| PyPDF2 | ❌ Texte brut | Non | Rapide |
| PDFMiner | ❌ Texte brut | Non | Lent |
| pdfplumber | ⚠️ Partiel | Oui | Moyen |
| **pymupdf4llm** | ✅ Bon Markdown | Oui | Rapide |
| marker | ✅ Excellent | Oui | Lent (ML) |

pymupdf4llm est le meilleur compromis : il produit du Markdown de bonne qualité, rapidement, sans dépendances lourdes. Il est construit sur PyMuPDF (la librairie C la plus rapide pour le PDF).

### Le code qu'on écrira

```python
import pymupdf4llm
import pathlib

def extract_pdf_to_markdown(pdf_path: str) -> str:
    """
    Prend un chemin vers un PDF et retourne le contenu en Markdown.

    pymupdf4llm analyse le PDF page par page :
    1. Il détecte les blocs de texte et leur taille de police
    2. Les gros textes deviennent des titres Markdown (##)
    3. Les listes à puces sont converties en listes Markdown (-)
    4. Les tableaux sont convertis en tableaux Markdown (|---|)
    5. Le tout est assemblé en un seul string Markdown
    """
    markdown_text = pymupdf4llm.to_markdown(pdf_path)
    return markdown_text
```

### Ce qui peut mal tourner (et comment on gère)

**Problème 1 : PDFs scannés (images)**
Certains vieux sujets pourraient être des scans. pymupdf4llm ne fait pas d'OCR par défaut. Si on tombe sur un PDF vide après extraction, on saura que c'est un scan. Solution : ajouter l'OCR plus tard (avec Tesseract).

**Problème 2 : Mise en page complexe (colonnes, encadrés)**
Les sujets 42 ont parfois des encadrés colorés pour les avertissements. Le parser peut mélanger l'ordre du texte. On vérifiera visuellement la sortie Markdown et on ajustera si besoin.

**Problème 3 : Caractères spéciaux (code C, symboles)**
Les sujets contiennent du code C avec des `*`, `&`, `{}`. Le parser pourrait les confondre avec du Markdown. On nettoiera ces cas dans l'Étape 2.

### Point de contrôle Étape 1
Après cette étape, on affichera le Markdown extrait dans le terminal pour vérifier visuellement que c'est correct. C'est crucial : si l'extraction est mauvaise, tout le reste de la pipeline sera mauvais. **Garbage in, garbage out.**

---

## ÉTAPE 2 — Chunking : Markdown → Liste de chunks

### Ce qu'on fait
On découpe le Markdown en morceaux logiques (chunks), chacun correspondant à une section du document. Chaque chunk embarque des métadonnées (nom du projet, section, numéro de page).

### La stratégie de découpe

On va découper sur les titres Markdown (`##`). Chaque section entre deux `##` devient un chunk :

```markdown
## Introduction                          ┌─ Chunk 1 ──────────────────────┐
Le projet ft_printf consiste à           │ texte: "Introduction\nLe projet│
recoder la fonction printf de la         │  ft_printf consiste à..."      │
libc. C'est un projet du cercle 1.       │ metadata:                      │
                                         │   source: "ft_printf.pdf"      │
                                         │   section: "Introduction"      │
                                         │   projet: "ft_printf"          │
                                         └────────────────────────────────┘
## Fonctions autorisées                  ┌─ Chunk 2 ──────────────────────┐
Les seules fonctions autorisées          │ texte: "Fonctions autorisées\n │
sont : write, malloc, free,             │  Les seules fonctions..."      │
va_start, va_arg, va_copy, va_end.       │ metadata:                      │
                                         │   source: "ft_printf.pdf"      │
                                         │   section: "Fonctions autor."  │
                                         │   projet: "ft_printf"          │
                                         └────────────────────────────────┘
```

### Pourquoi les métadonnées sont essentielles

Sans métadonnées, quand ChromaDB te retourne un chunk, tu sais juste que c'est du texte pertinent. Tu ne sais pas **d'où il vient**. Avec les métadonnées :

```
Sans métadonnées :
"Les fonctions autorisées sont write, malloc, free..."
→ Le LLM répond mais ne peut pas citer sa source

Avec métadonnées :
"Les fonctions autorisées sont write, malloc, free..."
  source: ft_printf.pdf | section: Fonctions autorisées
→ Le LLM peut dire : "D'après le sujet ft_printf (section Fonctions autorisées)..."
```

De plus, les métadonnées permettent de **filtrer les recherches**. Si un utilisateur demande "quelles fonctions pour ft_printf ?", tu peux dire à ChromaDB : "cherche uniquement dans les chunks où projet = ft_printf". C'est beaucoup plus précis.

### Le problème des chunks trop longs

Un modèle d'embedding a une **fenêtre de contexte maximale**. Pour `nomic-embed-text`, c'est 8192 tokens (~6000 mots). Si une section de PDF fait plus que ça, l'embedding sera tronqué et on perd de l'information.

On va donc ajouter une **garde-fou** : si un chunk fait plus de 1000 tokens (~750 mots), on le re-découpe avec un **overlap** :

```
Section très longue (1500 tokens) :
"aaaa bbbb cccc dddd eeee ffff gggg hhhh iiii jjjj kkkk..."

Avec overlap de 100 tokens :
┌─ Sub-chunk 2a ─────────────────┐
│ "aaaa bbbb cccc dddd eeee ffff │  (tokens 0-1000)
│  gggg hhhh"                     │
└────────────────────────────────┘
            ┌─ Sub-chunk 2b ─────────────────┐
            │ "gggg hhhh iiii jjjj kkkk..."  │  (tokens 900-1500)
            └────────────────────────────────┘
                    ▲
                    │
            OVERLAP : "gggg hhhh" apparaît dans les deux chunks
            Ça évite de couper une idée en plein milieu
```

L'overlap est un filet de sécurité : si une information est pile à la frontière entre deux sub-chunks, elle sera présente dans les deux.

### Le code qu'on écrira

```python
def chunk_markdown(markdown_text: str, source_filename: str,
                   max_chunk_size: int = 1000) -> list[dict]:
    """
    Découpe le Markdown en chunks par section (##).

    Retourne une liste de dictionnaires :
    [
        {
            "text": "contenu du chunk...",
            "metadata": {
                "source": "ft_printf.pdf",
                "section": "Fonctions autorisées",
                "chunk_id": "ft_printf_002"
            }
        },
        ...
    ]
    """
    sections = markdown_text.split("\n## ")  # Découpe sur les titres ##

    chunks = []
    for i, section in enumerate(sections):
        # Extraire le titre (première ligne)
        lines = section.strip().split("\n")
        title = lines[0].replace("# ", "")
        content = "\n".join(lines)

        # Si le chunk est trop long, re-découper avec overlap
        if len(content.split()) > max_chunk_size:
            sub_chunks = split_with_overlap(content, max_chunk_size, overlap=100)
            for j, sub in enumerate(sub_chunks):
                chunks.append({
                    "text": sub,
                    "metadata": {
                        "source": source_filename,
                        "section": title,
                        "chunk_id": f"{source_filename}_{i:03d}_{j}"
                    }
                })
        else:
            chunks.append({
                "text": content,
                "metadata": {
                    "source": source_filename,
                    "section": title,
                    "chunk_id": f"{source_filename}_{i:03d}"
                }
            })

    return chunks
```

### Point de contrôle Étape 2
On affichera chaque chunk avec son titre et sa taille. Tu pourras vérifier que :
- Chaque chunk correspond bien à une section logique
- Aucun chunk n'est trop long (> 1000 tokens) ni trop court (< 50 tokens)
- Les métadonnées sont correctes

---

## ÉTAPE 3 — Embedding : Chunks → Vecteurs

### Ce qu'on fait
On envoie chaque chunk de texte au modèle `nomic-embed-text` (via Ollama) et on récupère un vecteur de 768 dimensions en retour.

### Ce qui se passe concrètement

```
Ton script Python                      Ollama (localhost:11434)
─────────────────                      ───────────────────────
                                       nomic-embed-text chargé en RAM
                                       (270 Mo sur ton Apple Silicon)
    │                                      │
    │  POST /api/embeddings                │
    │  { "model": "nomic-embed-text",      │
    │    "prompt": "Le projet ft_printf    │
    │    consiste à recoder printf..." }   │
    │─────────────────────────────────────→│
    │                                      │
    │                                      │ Le modèle Transformer :
    │                                      │ 1. Tokenize le texte
    │                                      │ 2. Passe par 12 couches
    │                                      │    d'attention
    │                                      │ 3. Produit 768 nombres
    │                                      │
    │  { "embedding":                      │
    │    [0.023, -0.156, 0.892, ...] }     │
    │←─────────────────────────────────────│
    │                                      │
    ▼
On stocke ce vecteur avec le chunk
```

### Détail : que fait le modèle d'embedding en interne ?

Quand `nomic-embed-text` reçoit ton texte, voici ce qui se passe :

**1. Tokenization** — Le texte est découpé en tokens (sous-mots) :
```
"Le projet ft_printf consiste à recoder"
→ ["Le", " projet", " ft", "_", "print", "f", " consiste", " à", " rec", "oder"]
```
Chaque token a un ID numérique dans le vocabulaire du modèle (~32000 mots).

**2. Passage dans le Transformer** — Chaque token est transformé par 12 couches successives. À chaque couche, le mécanisme d'**attention** permet à chaque token de "regarder" tous les autres tokens et d'ajuster sa représentation en fonction du contexte. Le mot "printf" tout seul n'a pas le même embedding que "printf" dans "recoder printf en C" — le contexte modifie la représentation.

**3. Pooling** — À la fin des 12 couches, chaque token a son propre vecteur de 768 dimensions. Mais on veut UN SEUL vecteur pour tout le texte. On fait donc un **mean pooling** : la moyenne de tous les vecteurs de tokens. C'est ce vecteur final qui représente "le sens global du passage".

### Vitesse et performance

Sur ton Mac 16 Go avec `nomic-embed-text` :
- **~200-500 embeddings par seconde** (c'est très rapide)
- Un sujet PDF de 42 = environ 10-30 chunks
- 10 sujets PDF = environ 100-300 chunks
- **Temps total : quelques secondes** pour toute ta base

C'est instantané comparé à la génération de texte. Les embeddings sont beaucoup plus légers à calculer.

### Le code qu'on écrira

```python
import ollama

def embed_chunks(chunks: list[dict]) -> list[dict]:
    """
    Pour chaque chunk, génère un embedding via Ollama.

    Ajoute le vecteur directement dans chaque chunk :
    {
        "text": "...",
        "metadata": {...},
        "embedding": [0.023, -0.156, ...]  ← NOUVEAU
    }
    """
    for chunk in chunks:
        response = ollama.embeddings(
            model="nomic-embed-text",
            prompt=chunk["text"]
        )
        chunk["embedding"] = response["embedding"]
        # 768 nombres flottants

    return chunks
```

### Point de contrôle Étape 3
On vérifiera que :
- Chaque embedding a bien 768 dimensions
- On teste la similarité cosinus entre quelques chunks pour vérifier que des chunks proches sémantiquement ont des scores élevés

```python
# Test de sanité
from numpy import dot
from numpy.linalg import norm

def cosine_similarity(a, b):
    return dot(a, b) / (norm(a) * norm(b))

# On s'attend à ce que :
# similarité("fonctions autorisées write malloc") ↔ ("fonctions permises") ≈ 0.85+
# similarité("fonctions autorisées write malloc") ↔ ("la tour Eiffel")    ≈ 0.15-
```

Ce test est crucial : il te prouve que les embeddings capturent bien le sens avant de les stocker dans ChromaDB.

---

## ÉTAPE 4 — Stockage : Vecteurs → ChromaDB

### Ce qu'on fait
On stocke les chunks, leurs vecteurs et leurs métadonnées dans ChromaDB, une base de données vectorielle locale.

### Qu'est-ce que ChromaDB ?

ChromaDB est une base de données spécialisée dans le stockage et la recherche de vecteurs. Contrairement à une base SQL classique qui cherche par correspondance exacte (`WHERE nom = 'printf'`), ChromaDB cherche par **proximité vectorielle** : "donne-moi les 5 vecteurs les plus proches de ce vecteur-ci".

```
Base SQL classique :                  ChromaDB (base vectorielle) :
─────────────────────                 ─────────────────────────────
SELECT * FROM docs                    collection.query(
WHERE projet = 'printf'                 query_embeddings=[vecteur_question],
                                        n_results=5
→ Match exact sur une valeur            )

                                      → Les 5 chunks les plus proches
                                        sémantiquement de la question
```

### Comment ChromaDB stocke les données

ChromaDB organise les données en **collections** (l'équivalent d'une table SQL) :

```
Collection "42gpt_docs"
───────────────────────────────────────────────────────────
ID          │ Embedding (768 dim)  │ Document       │ Metadata
────────────┼─────────────────────┼────────────────┼──────────────────
printf_001  │ [0.023, -0.156,...] │ "Introduction  │ {source: "ft_printf.pdf",
            │                     │  Le projet..." │  section: "Introduction"}
────────────┼─────────────────────┼────────────────┼──────────────────
printf_002  │ [0.412, 0.731,...] │ "Fonctions     │ {source: "ft_printf.pdf",
            │                     │  autorisées..." │  section: "Fonctions aut."}
────────────┼─────────────────────┼────────────────┼──────────────────
minish_001  │ [0.198, -0.067,...] │ "Minishell est │ {source: "minishell.pdf",
            │                     │  un projet..." │  section: "Introduction"}
───────────────────────────────────────────────────────────
```

ChromaDB stocke **trois choses** pour chaque entrée :
1. **L'embedding** (le vecteur) → pour la recherche par similarité
2. **Le document** (le texte original) → pour le retourner dans les résultats
3. **Les métadonnées** (source, section...) → pour filtrer et citer les sources

### Où sont stockées les données physiquement ?

ChromaDB crée un dossier `chroma_db/` dans ton projet. Dedans, il y a des fichiers binaires optimisés (format HNSW). Pas besoin de serveur externe, pas de Docker, pas de configuration — c'est un simple dossier sur ton disque.

```
42gpt/
└── chroma_db/
    └── 42gpt_docs/           ← Ta collection
        ├── data_level0.bin   ← Les vecteurs (index HNSW)
        ├── header.bin        ← Métadonnées de l'index
        ├── length.bin        ← Tailles
        └── ...
```

Si tu veux repartir de zéro, tu supprimes le dossier et tu relances le script. C'est tout.

### Le code qu'on écrira

```python
import chromadb

def store_in_chromadb(chunks: list[dict], collection_name: str = "42gpt_docs"):
    """
    Stocke tous les chunks dans ChromaDB.

    ChromaDB a besoin de 4 listes parallèles :
    - ids        : identifiants uniques de chaque chunk
    - documents  : les textes originaux
    - embeddings : les vecteurs (768 dimensions)
    - metadatas  : les métadonnées (source, section...)
    """
    # Initialiser ChromaDB (crée le dossier automatiquement)
    client = chromadb.PersistentClient(path="./chroma_db")

    # Créer ou récupérer la collection
    # Si elle existe déjà, on la supprime et on la recrée (pour l'instant)
    try:
        client.delete_collection(collection_name)
    except:
        pass
    collection = client.create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"}  # On utilise la similarité cosinus
    )

    # Préparer les données
    ids = [chunk["metadata"]["chunk_id"] for chunk in chunks]
    documents = [chunk["text"] for chunk in chunks]
    embeddings = [chunk["embedding"] for chunk in chunks]
    metadatas = [chunk["metadata"] for chunk in chunks]

    # Insérer tout d'un coup (batch)
    collection.add(
        ids=ids,
        documents=documents,
        embeddings=embeddings,
        metadatas=metadatas
    )

    print(f"✅ {len(chunks)} chunks stockés dans ChromaDB")
    return collection
```

### Que signifie `hnsw:space: cosine` ?

HNSW (Hierarchical Navigable Small World) est l'**algorithme d'indexation** utilisé par ChromaDB. C'est ce qui permet de chercher parmi des milliers de vecteurs en quelques millisecondes au lieu de comparer avec chacun un par un.

Imagine que tu cherches le restaurant le plus proche de chez toi. La méthode brute serait de calculer la distance avec TOUS les restaurants de la ville. HNSW construit un "graphe de voisins" qui permet de naviguer rapidement vers les résultats les plus proches, un peu comme demander à chaque personne "qui est ton voisin le plus proche ?" en chaîne.

`cosine` indique qu'on mesure la distance par similarité cosinus (angle entre vecteurs) plutôt que par distance euclidienne (longueur entre vecteurs). Pour du texte, le cosinus est toujours meilleur.

### Point de contrôle Étape 4
On vérifiera que :
- Le nombre de documents dans ChromaDB correspond au nombre de chunks créés
- Une requête de test retourne des résultats cohérents

---

## ÉTAPE 5 (BONUS) — Premier test de requête

Ce n'est plus de l'ingestion mais c'est la preuve que tout fonctionne. On écrira un petit script `query.py` :

```python
def query_rag(question: str, n_results: int = 3):
    """
    1. Transforme la question en embedding
    2. Cherche les chunks les plus proches dans ChromaDB
    3. Construit un prompt avec le contexte
    4. Envoie à Mistral
    5. Retourne la réponse + les sources
    """

    # 1. Embedding de la question
    question_embedding = ollama.embeddings(
        model="nomic-embed-text", prompt=question
    )["embedding"]

    # 2. Recherche dans ChromaDB
    results = collection.query(
        query_embeddings=[question_embedding],
        n_results=n_results
    )

    # 3. Construction du prompt
    context = "\n\n---\n\n".join(results["documents"][0])
    sources = [m["source"] + " > " + m["section"] for m in results["metadatas"][0]]

    prompt = f"""Tu es 42GPT, un assistant pour les étudiants de l'école 42.
Réponds à la question en te basant UNIQUEMENT sur le contexte fourni.
Si l'information n'est pas dans le contexte, dis-le honnêtement.
Cite tes sources à la fin de ta réponse.

CONTEXTE :
{context}

QUESTION : {question}

RÉPONSE :"""

    # 4. Envoi à Mistral
    response = ollama.chat(
        model="mistral",
        messages=[{"role": "user", "content": prompt}]
    )

    # 5. Affichage
    print(f"🤖 Réponse : {response['message']['content']}")
    print(f"📚 Sources : {', '.join(sources)}")
```

---

## Récapitulatif visuel complet

```
ft_printf.pdf    minishell.pdf    philosophers.pdf
     │                │                │
     ▼                ▼                ▼
┌────────────────────────────────────────────┐
│  ÉTAPE 1 — pymupdf4llm                    │
│  PDF → Markdown                            │
│  "On transforme le PDF en texte lisible"   │
└────────────────────┬───────────────────────┘
                     ▼
      ft_printf.md  minishell.md  philosophers.md
                     │
                     ▼
┌────────────────────────────────────────────┐
│  ÉTAPE 2 — Chunking par section ##         │
│  Markdown → Liste de chunks + métadonnées  │
│  "On découpe en morceaux logiques"         │
│                                            │
│  Garde-fous :                              │
│  - Trop long ? → Re-découpe avec overlap   │
│  - Trop court ? → Fusionne avec le suivant │
│  - Métadonnées : source, section, chunk_id │
└────────────────────┬───────────────────────┘
                     ▼
      [{text: "...", metadata: {...}}, ...]
      ~50-200 chunks au total
                     │
                     ▼
┌────────────────────────────────────────────┐
│  ÉTAPE 3 — nomic-embed-text via Ollama     │
│  Chunks → Vecteurs 768 dimensions          │
│  "On transforme le sens en nombres"        │
│                                            │
│  ~200-500 embeddings/sec sur Mac M-series  │
│  Temps total : quelques secondes           │
└────────────────────┬───────────────────────┘
                     ▼
      [{text, metadata, embedding: [768 floats]}, ...]
                     │
                     ▼
┌────────────────────────────────────────────┐
│  ÉTAPE 4 — ChromaDB                        │
│  Vecteurs → Base vectorielle locale        │
│  "On stocke tout pour chercher vite"       │
│                                            │
│  Index HNSW + Similarité cosinus           │
│  Dossier : ./chroma_db/                    │
└────────────────────┬───────────────────────┘
                     ▼
              BASE PRÊTE !
                     │
                     ▼
┌────────────────────────────────────────────┐
│  ÉTAPE 5 — Test de requête                 │
│  Question → Embedding → ChromaDB search    │
│  → Contexte + Question → Mistral → Réponse │
│                                            │
│  "Quelles fonctions pour ft_printf ?"      │
│  → "write, malloc, free, va_start..."      │
│  → Source : ft_printf.pdf > Fonctions aut. │
└────────────────────────────────────────────┘
```

---

## Points d'attention importants

### 1. La qualité de l'extraction PDF est critique
Si pymupdf4llm produit du Markdown sale, tout le reste sera dégradé. On vérifiera TOUJOURS la sortie de l'Étape 1 avant de continuer.

### 2. La taille des chunks impacte directement la qualité
- Trop petit (< 100 tokens) → pas assez de contexte, embedding bruité
- Trop grand (> 1500 tokens) → embedding "moyenné", recherche moins précise
- Idéal : 200-800 tokens par chunk

### 3. Le prompt de l'Étape 5 est crucial
La façon dont on injecte le contexte dans le prompt de Mistral détermine la qualité des réponses. On itérera sur ce prompt au fil du temps.

### 4. L'idempotence de la pipeline
Le script doit pouvoir être relancé plusieurs fois sans problème. On supprime et recrée la collection ChromaDB à chaque exécution (pour l'instant).

### 5. Tout est en local
Aucune donnée ne quitte ton Mac. Ollama tourne en local, ChromaDB est un fichier local, les PDFs restent chez toi. C'est important pour les données de 42 qui pourraient être confidentielles.
