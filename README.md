# Carteira Recomendada Multiagente

Sistema pessoal que monta e acompanha uma carteira de ações de longo prazo da B3.
Apoia a decisão e **nunca executa ordens**. Arquitetura e regras: ver `CLAUDE.md`.

## Primeiros passos

```bash
uv sync                          # cria .venv com Python 3.12 e instala o projeto + ferramentas de dev
uv run pre-commit install        # liga os hooks no git commit
cp .env.example .env             # preencha os valores (o .env nunca vai para o git)
docker compose up -d --wait      # sobe o Postgres de desenvolvimento (cria os papéis)
uv run --env-file .env alembic upgrade head   # cria as tabelas
```
