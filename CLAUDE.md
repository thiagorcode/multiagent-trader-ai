# Carteira Recomendada Multiagente

Sistema pessoal que monta uma carteira de ações de longo prazo da B3 (com small caps),
sugere compras/vendas a partir da carteira real do usuário, guarda o histórico de cada
recomendação e mede a performance contra Ibovespa, SMLL, IDIV e CDI.

Uso pessoal. O sistema apoia a decisão e **nunca executa ordens**.

## Documentação e tarefas (Notion)

- Projeto e documentação: https://app.notion.com/p/431fd6f13a5181d58cb8d124804708f8
- Tarefas: banco "Tarefas" do board Agile Programming, filtradas pelo projeto, prefixo F0.x a F9.x.
  Cada tarefa tem "Pronto quando" (critérios de aceite) e "Depende de".
- Ao concluir uma tarefa, conferir todos os itens de "Pronto quando" antes de considerá-la feita.

## Fluxo de cada tarefa (agentes em `.claude/agents/`)

1. Explicar o problema e a decisão; implementar com testes e experimento de falha. Tarefas médias
   e grandes vão para o agente **`backend`**, que para e devolve dúvidas (convenção, fonte nova,
   regra inviolável); a sessão principal responde ou leva ao usuário e retoma o mesmo agente.
2. **`code-reviewer`** revisa todo o código escrito antes de dizer que a tarefa está pronta ou de
   commitar. Achados 🔴 são corrigidos e revisados de novo; os achados vão para o usuário.
3. **`critico`** avalia a tarefa (critérios com evidência, definições, dado real, atalhos, riscos
   para frente). A sessão principal faz a triagem de cada achado (corrigir, adiar, descartar).
   - **Modo supervisionado** (atual): mostrar achados + triagem ao usuário antes de alterar algo.
   - **Modo autônomo**: depois de 3 tarefas seguidas em que o usuário aceitou a triagem sem mudar.
   - **Sempre perguntar**, mesmo no autônomo: convenção/definição, fonte de dado nova, regra
     inviolável, apagar dado, mudar "Pronto quando".
   - Cada rodada vai para `.claude/critico-rodadas.md` (tarefa, achados, triagem, veredito do usuário).
4. **`notion-tarefas`** atualiza a tarefa no Notion, recebendo o que foi feito e a evidência
   (comandos rodados, resultados, commit). Ele é o único que edita tarefas no Notion.

**Antes de levar ao usuário** qualquer problema, decisão pendente, achado do crítico ou explicação
técnica, a sessão principal passa o texto pelo **`explicador`**. Ele destaca o que importa e
reescreve para quem investe e conhece fundamentos básicos, mas não é do mercado. Ele não muda
fatos nem opções; o que ele marcar em "⚠️ Conferir" a sessão principal resolve antes de enviar.

**Comunicação com o usuário:** durante o desenvolvimento, sem mensagens de progresso. Escrever só
quando houver decisão ou revisão para ele (agrupadas numa mensagem) ou ao entregar o resumo do que
foi feito.

## Git (branches, commits e a trava da main)

- **`develop`** é a branch de integração. Toda tarefa nasce dela: `git switch develop` e
  `git switch -c fX.Y-nome-curto`.
- Os agentes (sessão principal e `backend`) **podem commitar** na branch da tarefa sem pedir, com
  as checagens passando (o pre-commit roda sozinho), em commits pequenos por assunto.
- **Merge na `develop`** (`git merge --no-ff fX.Y-...`) só depois do `code-reviewer` sem 🔴 e da
  triagem do `critico`. Quem faz o merge é a sessão principal (ou o `backend`, se ela pedir).
- **`main` é protegida**: nenhum agente faz checkout, commit, merge, reset ou push nela. A
  promoção `develop` → `main` é só do usuário, via PR no GitHub. Travas (testadas):
  - hook `reference-transaction`: recusa qualquer alteração de `refs/heads/main` local;
  - hook `pre-push`: recusa push para `main`;
  - `.claude/settings.json`: nega `git checkout/switch main`, `push ... main`, `branch -f main`.
  O usuário libera de propósito com `PERMITIR_MAIN=1 git ...` (agentes nunca usam isso).
- Push: só quando o usuário pedir (para `develop` ou branches de tarefa; nunca `main`).
- Agentes em paralelo não podem dividir a mesma pasta em branches diferentes: rode um por vez ou
  use worktree (`isolation: "worktree"` no Agent).

## Modo de trabalho

O autor está estudando arquitetura de software (experiência prévia com Node.js/TypeScript,
iniciante em parte do ecossistema Python de dados).

- Antes de implementar, explique o problema e a decisão (o que resolve, alternativas, limites).
- Defina termos técnicos na primeira vez que aparecerem.
- Explique cada comando e configuração relevante; não entregue só uma sequência para copiar.
- Inclua um jeito de verificar o resultado e, quando seguro, um experimento de falha.
- Aponte primeiro problemas de corretude, segurança e confiabilidade; depois melhorias.
- Nunca diga que algo foi testado sem ter executado.
- Responda em português; nomes técnicos em inglês quando forem padrão de mercado.

## Arquitetura

**Estilo:** monólito modular executado como pipeline em lote (pipes and filters).
Sem microsserviços, filas ou Kubernetes: nenhum atributo de qualidade pede isso hoje.

**Atributos de qualidade prioritários:** corretude, auditabilidade, reprodutibilidade,
evolutividade, baixo custo de operação. Latência e escala têm prioridade baixa.

**Fluxo:**
Coleta → Cálculo → Filtros/Vetos → Cenários (IA) → 5 agentes de análise em paralelo (IA)
→ Criador → Validador da carteira → Analista de ajustes → Validador de ordens → Snapshot

**Módulos e fronteiras:**

| Módulo | Responsabilidade | Pode depender de |
|---|---|---|
| `coletor` | Adaptadores das fontes (CVM, BCB, B3, FRED) | interfaces, banco |
| `calculo` | Indicadores, valuation, nota setorial, réguas | nada externo (puro) |
| `agentes` | Agentes ADK, contratos Pydantic, validação | interfaces (`ModeloIA`), calculo |
| `carteira` | Criador, validadores, analista de ajustes, snapshot | calculo, agentes |
| `performance` | Cotas, métricas | banco |
| `dashboard` | Streamlit, **somente leitura** do banco | banco |

Base compartilhada: `config` (modelos Pydantic dos YAMLs) e `interfaces` (portas `FonteMacro`,
`FontePrecos`, `FonteProventos`, `FonteBalancos`, `ModeloIA` + objetos de valor). Não dependem
de nenhum outro módulo; todos podem depender delas. `cli` é a raiz de composição.

O núcleo (`calculo`, `carteira`) não importa adaptadores. Fronteiras verificadas por import-linter
(contratos em `pyproject.toml`, `uv run lint-imports`) no pre-commit e no CI.

## Regras invioláveis

1. **O código calcula, a IA interpreta.** Nenhum agente busca ou inventa números. Recebe dados
   prontos, ajusta a nota calculada dentro do limite (±2; Macro ±3) e justifica.
2. **Toda saída de agente é validada** contra o contrato Pydantic: ajuste dentro do limite e
   todo número citado existe na entrada. Falhou → nova tentativa → se falhar de novo, ativo
   fica fora da execução com alerta.
3. **Histórico só cresce (append-only).** Execuções, notas, carteiras e alertas nunca sofrem
   UPDATE. Nova recomendação = nova versão.
4. **Toda execução tem um `execucao_id`** e grava config, versão dos prompts e modelo usados.
5. **Coletas são idempotentes** (upsert por chave única, ex.: ticker + data), com timeout e
   novas tentativas com backoff exponencial.
6. **Validadores só notificam**, nunca alteram a carteira. A decisão final é do usuário.
7. **Segredos só em variáveis de ambiente.** Nunca commitar chaves; `.env` no .gitignore.
8. **IA só roda para ativos que passaram nos filtros e vetos**, e há teto de custo por execução.
9. **Sem extração de sites** como Status Invest ou Investidor10.

## Stack

- Python 3.12 · uv (dependências) · ruff (lint/format) · pytest · mypy
- Google ADK (Python) com modelo Claude; `SequentialAgent` + `ParallelAgent`; `output_schema` Pydantic
- Pydantic para config, réguas e contratos dos agentes
- PostgreSQL (Docker Compose no desenvolvimento) · SQLAlchemy · Alembic · JSONB para campos flexíveis
- pandas · Streamlit
- Agendamento: cron ou GitHub Actions (mensal no 5º dia útil, pós-Copom D+1, diário)

## Fontes de dados (todas gratuitas)

| Dado | Fonte |
|---|---|
| Cotações históricas | Arquivo de séries históricas da B3 |
| Dividendos / preço ajustado | Proventos (B3 ou bolsai grátis) — ponto mais difícil |
| Balanços DFP/ITR, insiders | Portal de dados abertos da CVM |
| Selic, IPCA, câmbio, crédito | API SGS do Banco Central |
| Expectativas | Boletim Focus (API Olinda do BCB) |
| Juro real (NTN-B) | Taxas do Tesouro Direto (dados abertos do Tesouro Transparente) |
| Índices, composição, aluguel | Dados públicos da B3 |
| Juros e macro dos EUA | FRED (chave gratuita) |
| Conferência dos cálculos | bolsai, plano grátis |

## Configuração

- `config/config_carteira.yaml`: perfil, limites, pesos, vetos, cadência, fatores, matriz setor × fator
- `config/rubricas_agentes.yaml`: réguas de nota de cada agente e contrato de saída
- Itens marcados `# REVISAR` ainda dependem de decisão do usuário (tarefa F0.1)

## Score (resumo)

- nota do agente = 0,6 × base + 0,2 × otimista + 0,2 × pessimista
- nota efetiva = 5 + (nota − 5) × confiança
- score = Σ peso do critério × nota efetiva (pesos padrão ou small cap)
- entra na carteira com score ≥ 6,5; sai abaixo de 5,5; troca só com +1 ponto
- pesos ∝ (score − 5), com limites por ativo, setor e small cap, e redistribuição

## Comandos

Código em `src/trader_ai/<módulo>/`, testes em `tests/`, config em `config/`.

```bash
uv sync                         # instala projeto + ferramentas de dev (Python 3.12 via .python-version)
uv run pre-commit install       # liga os hooks no git commit (uma vez por clone)
./scripts/instalar-travas-git.sh  # trava da main: hooks reference-transaction e pre-push (uma vez por clone)
uv run ruff check --fix         # lint
uv run ruff format              # formatação
uv run mypy                     # tipos (strict)
uv run lint-imports             # fronteiras dos módulos
uv run pytest                   # testes (os de banco são pulados sem .env)
uv run --env-file .env pytest   # testes incluindo banco (cada teste cria e apaga um banco temporário)
uv run pre-commit run --all-files  # tudo que o commit roda
uv run trader validar-config    # valida os YAMLs de config/, incl. bancos_ifdata.yaml (exit 1 se inválidos)
uv run --env-file .env trader coletar-macro      # séries do BCB (SGS) -> banco, incremental
uv run --env-file .env trader coletar-focus      # expectativas do Focus (mediana) -> banco
uv run --env-file .env trader coletar-ntnb       # juro real da NTN-B mais longa (Tesouro Direto,
                                                 # CSV de ~15 MB com todo o histórico) -> series_macro
uv run --env-file .env trader coletar-precos     # cotações B3 (COTAHIST anual), 5 anos, por ano
uv run --env-file .env trader coletar-indices    # carteira do dia de IBOV, SMLL e IDIV
uv run --env-file .env trader atualizar-diario   # job diário: preços (COTAHIST diário), índices, SGS, NTN-B,
                                                 # benchmarks IBOV/SMLL/IDIV/CDI; exit 1 se algo falhou
uv run --env-file .env trader coletar-balancos   # DFP (6 anos) e ITR (2 anos) da CVM + composição do capital
                                                 # (ações, sem unidade na fonte), ~10 min na 1ª vez
uv run --env-file .env trader coletar-cadastro   # cadastro da CVM: setor de cada empresa
uv run --env-file .env trader coletar-prudencial # IF.data/BCB: Basileia, capital principal, inadimplência > 90d, 8 trimestres
uv run --env-file .env trader coletar-codigos    # ticker -> CNPJ pelo FCA da CVM (ano atual + anterior)
uv run --env-file .env trader montar-universo    # IBOV+SMLL -> ativos (setor, small cap, ADTV, filtros);
                                                 # exige índices, preços, cadastro e códigos coletados;
                                                 # setores/correções: config/cadastro_ativos.yaml
docker compose up -d --wait     # Postgres 18 de dev (exige .env; copie de .env.example)
docker compose down             # para o banco (dados ficam no volume; -v apaga)
uv run --env-file .env alembic upgrade head      # aplica migrações (usa DATABASE_URL_ADMIN)
uv run --env-file .env alembic revision --autogenerate -m "..."  # nova migração: REVISAR o arquivo
uv run --env-file .env alembic check             # modelos e banco em sincronia?
```

Banco: três papéis. `trader` (dono, só migrações), `trader_app` (pipeline: INSERT em tudo,
UPDATE só nas tabelas de coleta, nunca DELETE) e `trader_leitura` (dashboard: só SELECT).
Os papéis com login são criados por `docker/postgres-init/01-papeis.sh`; os GRANTs ficam nas
migrações. Mudou permissão ou tabela? Nova migração, com os GRANTs da tabela nova.

CI (`.github/workflows/ci.yml`) roda `uv sync --locked`, ruff check, ruff format --check, mypy, lint-imports e pytest.
