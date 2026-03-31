# 42GPT — Brainstorming BMAD

## 1. Business Context (Pourquoi ce projet ?)

**Problème identifié :** Les étudiants de l'école 42 doivent naviguer entre de multiples sources d'information (site intra, sujets de projets, wiki, forums, Slack/Discord) pour trouver des réponses à leurs questions. L'information est fragmentée, parfois obsolète, et il n'existe pas d'assistant centralisé.

**Solution proposée :** **42GPT** — un chatbot conversationnel alimenté par un LLM local, connecté à la base documentaire de l'école 42 via un système de RAG (Retrieval-Augmented Generation). Les étudiants authentifiés via l'API 42 peuvent poser des questions en langage naturel et obtenir des réponses sourcées.

**Double objectif :**
- **Pédagogique** : Comprendre de A à Z comment fonctionne un RAG, les embeddings, les vector stores, et comment orchestrer un LLM local
- **Produit** : Livrer un chatbot fonctionnel et utile pour la communauté 42


---

## 2. Market & User Analysis (Pour qui ?)

**Utilisateurs primaires :** Étudiants de l'école 42 (tous campus)

**Cas d'usage principaux :**
- "Quels sont les prérequis pour commencer ft_transcendence ?"
- "Explique-moi la différence entre le cercle 2 et le cercle 3"
- "Quel est le barème de correction de minishell ?"
- "Quand est la prochaine piscine ?"
- "Comment fonctionne le système de blackhole ?"

**Utilisateurs secondaires (phase future) :**
- Bocal / Staff de 42 (pour répondre aux questions récurrentes)
- Nouveaux candidats en piscine


---

## 3. Architecture Technique

### 3.1 Vue d'ensemble

```
┌─────────────────────────────────────────────────────┐
│                    FRONTEND                          │
│              (Next.js / TypeScript)                  │
│         Auth OAuth2 via API 42 + Chat UI             │
└──────────────────────┬──────────────────────────────┘
                       │ REST / WebSocket
┌──────────────────────▼──────────────────────────────┐
│                    BACKEND                           │
│              (FastAPI / Python)                       │
│                                                      │
│  ┌─────────────┐  ┌──────────────┐  ┌────────────┐ │
│  │  Auth 42     │  │  RAG Engine  │  │  Agents    │ │
│  │  (OAuth2)    │  │  (Pipeline)  │  │  (Phase 2) │ │
│  └─────────────┘  └──────┬───────┘  └────────────┘ │
│                          │                           │
│  ┌───────────────────────▼───────────────────────┐  │
│  │            ORCHESTRATEUR                       │  │
│  │     (LangChain ou LlamaIndex)                 │  │
│  │                                                │  │
│  │  1. Reçoit la question                        │  │
│  │  2. Génère l'embedding de la question         │  │
│  │  3. Cherche dans le vector store              │  │
│  │  4. Construit le prompt avec le contexte      │  │
│  │  5. Envoie au LLM local                       │  │
│  │  6. Retourne la réponse + sources             │  │
│  └───────────────────────┬───────────────────────┘  │
│                          │                           │
│  ┌───────────────────────▼───────────────────────┐  │
│  │              LLM LOCAL                         │  │
│  │      Ollama (Mistral 7B / Llama 3.1 8B)       │  │
│  │      Sur Mac Apple Silicon 16 Go              │  │
│  └───────────────────────────────────────────────┘  │
│                                                      │
│  ┌───────────────────────────────────────────────┐  │
│  │           VECTOR STORE                         │  │
│  │    ChromaDB (local) ou Qdrant (Docker)         │  │
│  └───────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────┐
│              DATA PIPELINE (Ingestion)                │
│                                                       │
│  Sources :                                            │
│  ├── API 42 (token OAuth2) → projets, cursus, users  │
│  ├── Sujets PDF → parsing + chunking                 │
│  ├── Pages wiki / documentation                      │
│  └── Scraping site intra 42                          │
│                                                       │
│  Pipeline :                                           │
│  1. Collecte (scripts Python + API 42)               │
│  2. Parsing (PDF, HTML, Markdown)                    │
│  3. Chunking (découpe en morceaux ~500 tokens)       │
│  4. Embedding (modèle local: nomic-embed-text)       │
│  5. Stockage (ChromaDB / Qdrant)                     │
└──────────────────────────────────────────────────────┘
```

### 3.2 Stack technique retenue

| Composant | Technologie | Justification |
|-----------|-------------|---------------|
| **LLM local** | Ollama + Mistral 7B (ou Llama 3.1 8B) | Tourne sur Mac 16 Go, bon en français, facile à installer |
| **Embeddings** | nomic-embed-text (via Ollama) | Modèle d'embedding local, performant, gratuit |
| **Vector Store** | ChromaDB | Simple, Python-native, idéal pour démarrer |
| **Orchestration RAG** | LangChain (Python) | Écosystème riche, bien documenté, communauté active |
| **Backend API** | FastAPI (Python) | Rapide, moderne, async, parfait pour servir le LLM |
| **Frontend** | Next.js (TypeScript) | Auth OAuth2, SSR, bon DX, écosystème React |
| **Auth** | OAuth2 via API 42 | Authentifie les étudiants avec leur compte 42 |
| **Conteneurisation** | Docker / Docker Compose | Reproductibilité, déploiement facile |


---

## 4. Concepts clés à maîtriser

### 4.1 Qu'est-ce qu'un RAG ?

**RAG = Retrieval-Augmented Generation**

Le principe est simple : au lieu de demander au LLM de répondre uniquement avec ses connaissances internes (training data), on lui fournit du **contexte pertinent** extrait de tes documents avant qu'il ne génère sa réponse.

```
Sans RAG :  Question → LLM → Réponse (parfois fausse, "hallucination")
Avec RAG :  Question → Recherche docs → Contexte + Question → LLM → Réponse sourcée
```

### 4.2 Les étapes d'un RAG

1. **Ingestion** : Collecter et préparer les documents
2. **Chunking** : Découper les documents en morceaux digestibles (~500 tokens)
3. **Embedding** : Transformer chaque chunk en vecteur numérique (représentation sémantique)
4. **Indexation** : Stocker ces vecteurs dans une base vectorielle
5. **Retrieval** : Quand une question arrive, la transformer en vecteur et chercher les chunks les plus similaires
6. **Generation** : Envoyer la question + les chunks pertinents au LLM pour générer une réponse

### 4.3 Alternatives et compléments au RAG

| Technique | Description | Quand l'utiliser |
|-----------|-------------|------------------|
| **RAG classique** | Recherche vectorielle + LLM | Base de départ, fonctionne bien pour 80% des cas |
| **Fine-tuning** | Ré-entraîner le modèle sur tes données | Quand tu veux un "ton" spécifique 42, coûteux en compute |
| **RAG + Reranking** | Ajouter un modèle de reranking après la recherche vectorielle | Améliorer la pertinence des résultats |
| **RAG Fusion** | Générer plusieurs variantes de la question, chercher pour chacune | Meilleur recall sur les questions ambiguës |
| **GraphRAG** | Construire un graphe de connaissances en plus du vector store | Relations complexes entre entités (projets → prérequis → compétences) |
| **Hybrid Search** | Combiner recherche vectorielle + recherche par mots-clés (BM25) | Quand les termes exacts comptent (noms de projets, commandes) |
| **Agentic RAG** | Le LLM décide quand et comment chercher (agents) | Phase 2 — actions via l'API 42 |


---

## 5. Roadmap par phases

### Phase 1 — "Hello RAG" (Semaines 1-2) 🎯 TU ES ICI
**Objectif : Installer un LLM local et faire un premier RAG minimal**

- [ ] Installer Ollama sur Mac
- [ ] Télécharger Mistral 7B (`ollama pull mistral`)
- [ ] Tester le chat en CLI (`ollama run mistral`)
- [ ] Installer ChromaDB + LangChain
- [ ] Créer un script Python qui :
  - Charge 2-3 sujets PDF de 42
  - Les découpe en chunks
  - Crée les embeddings
  - Les stocke dans ChromaDB
  - Pose une question et obtient une réponse sourcée
- [ ] **Livrable : script Python fonctionnel, premier RAG qui marche**

### Phase 2 — Data Pipeline (Semaines 3-4)
**Objectif : Construire l'ingestion complète des données 42**

- [ ] Connecter l'API 42 (OAuth2, token)
- [ ] Scraper/collecter les données : sujets, wiki, infos cursus
- [ ] Parser les différents formats (PDF, HTML, JSON API)
- [ ] Optimiser le chunking (taille, overlap, métadonnées)
- [ ] Tester différents modèles d'embedding
- [ ] Évaluer la qualité du retrieval (recall, precision)

### Phase 3 — Backend API (Semaines 5-6)
**Objectif : Exposer le RAG via une API propre**

- [ ] Créer l'API FastAPI
- [ ] Endpoint `/chat` (question → réponse + sources)
- [ ] Endpoint `/auth` (OAuth2 42)
- [ ] Gestion des sessions / historique de conversation
- [ ] Streaming des réponses (SSE ou WebSocket)

### Phase 4 — Frontend (Semaines 7-8)
**Objectif : Interface utilisateur complète**

- [ ] Next.js + TypeScript
- [ ] Page de login OAuth2 42
- [ ] Interface de chat (style ChatGPT)
- [ ] Affichage des sources avec liens
- [ ] Historique des conversations

### Phase 5 — Optimisation & Agents (Semaines 9+)
**Objectif : Améliorer la qualité et ajouter des actions**

- [ ] Hybrid search (vectoriel + BM25)
- [ ] Reranking des résultats
- [ ] Agents pour actions via API 42 (inscrire à un projet, vérifier la correction, etc.)
- [ ] Évaluation systématique (RAGAS, dataset de test)
- [ ] Fine-tuning éventuel sur le corpus 42


---

## 6. Décisions techniques ouvertes

| Question | Options | Recommandation |
|----------|---------|----------------|
| LLM principal ? | Mistral 7B vs Llama 3.1 8B vs Phi-3 | Commencer avec Mistral 7B (bon en français), tester les autres |
| Framework RAG ? | LangChain vs LlamaIndex | LangChain (plus de tutos, communauté plus large) |
| Vector Store ? | ChromaDB vs Qdrant vs Weaviate | ChromaDB pour démarrer (le plus simple), migrer si besoin |
| Chunking strategy ? | Fixed size vs Semantic vs Par section | Fixed size avec overlap pour commencer (simple et efficace) |
| Frontend framework ? | Next.js vs Nuxt vs SvelteKit | Next.js (TypeScript natif, écosystème React, auth facile) |


---

## 7. Risques identifiés

| Risque | Impact | Mitigation |
|--------|--------|------------|
| LLM 7B trop limité en qualité | Moyen | Tester plusieurs modèles, optimiser les prompts, envisager 13B |
| Données 42 insuffisantes | Haut | Commencer avec les sujets PDF (facile), élargir progressivement |
| Hallucinations du LLM | Haut | Toujours montrer les sources, prompt engineering strict |
| Performance sur Mac 16 Go | Moyen | Quantization Q4, optimiser le context window |
| Auth OAuth2 complexe | Faible | Bien documentée par 42, nombreux exemples existants |


---

## 8. Prochaine étape immédiate

### 8.1 Pipeline d'ingestion 
1. PDF → Markdown        (pymupdf4llm)
2. Markdown → Chunks     (découpe par "##")
3. Chunks → Embeddings   (nomic-embed-text via Ollama)
4. Embeddings → ChromaDB (avec métadonnées source + section)

### 8.2 Pipeline de requête
1. Question → Embedding  (nomic-embed-text)
2. ChromaDB → Top-3 chunks les plus proches
3. Chunks + Question → Prompt
4. Mistral → Réponse avec sources citées

