
# Khoda Storefront

Storefront independente da Khoda, desenvolvido com FastAPI e PostgreSQL. O projeto implementa uma experiência de comércio eletrônico com catálogo público, carrinho e integração com o sistema administrativo.

## Demonstração visual

### Página inicial

Página principal da loja, com identidade visual, navegação e apresentação do catálogo.

![Página inicial do Khoda Storefront](docs/khoda-storefront-home.webp)

## Funcionalidades

- Catálogo público com busca, filtros por categoria e ordenação.
- Páginas de produtos e variantes comerciais.
- Carrinho com persistência e controle de sessão.
- Integração de catálogo com sistema administrativo por API.
- Autenticação máquina a máquina (M2M), escopos e controle de acesso.
- Sincronização idempotente de dados e identidades externas.
- Gestão de fornecedores e validação de conformidade.
- Regras de publicação baseadas em aprovação de fornecedores, avaliações e evidências.
- Suporte a armazenamento de imagens privado.
- Proteção CSRF e verificações de saúde da aplicação.

## Tecnologias

- Python 3.12
- FastAPI
- SQLAlchemy 2
- PostgreSQL 16
- Alembic
- Pydantic Settings
- Jinja2
- HTML, CSS e JavaScript
- Docker e Docker Compose
- Pytest e Ruff

## Arquitetura

A aplicação utiliza uma arquitetura de monólito modular, separando responsabilidades em módulos:

- `authentication`: modelos de autenticação e autorização.
- `catalog`: catálogo, publicação, sincronização e imagens.
- `cart`: carrinho e operações comerciais.
- `integration_auth`: autenticação e operações de integração.
- `supplier_compliance`: fornecedores, avaliações e evidências de conformidade.
- `core`: configurações, banco de dados, CSRF, middleware e armazenamento.

O projeto é independente do sistema administrativo Khoda, comunicando-se por contratos de integração definidos.

## Executar com Docker

Requisitos: Docker e Docker Compose.

Clone o repositório:

```bash
git clone https://github.com/ricardodiass/khoda-storefront.git
cd khoda-storefront
```

Configure as variáveis:

```bash
cp .env.example .env
```

Edite `.env` e configure pelo menos:

- `POSTGRES_PASSWORD`: senha forte para o PostgreSQL.
- `CSRF_SECRET_KEY`: segredo aleatório com pelo menos 32 caracteres.

Gere um segredo com:

```bash
openssl rand -hex 32
```

Inicie a aplicação:

```bash
docker compose up --build -d
```

A aplicação ficará disponível em:

http://localhost:8002

Verifique o estado:

```bash
docker compose ps
docker compose logs -f app
```

As migrations são aplicadas automaticamente antes da inicialização do servidor.

## Desenvolvimento local

Crie e ative um ambiente virtual:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Instale as dependências:

```bash
pip install -e ".[dev]"
```

Configure o `.env` conforme as instruções anteriores e inicie o PostgreSQL:

```bash
docker compose up -d db
```

Aplique as migrations:

```bash
alembic upgrade head
```

Inicie a aplicação:

```bash
uvicorn app.main:app --reload --port 8000
```

## Testes e qualidade

Com o PostgreSQL disponível e as variáveis configuradas:

```bash
ruff check app tests migrations
pytest -q
```

As migrations podem ser validadas com:

```bash
alembic upgrade head
alembic current
```

O GitHub Actions executa automaticamente o Ruff, as migrations e os testes em pushes e pull requests direcionados à `main`.

## Documentação técnica

- [Modelagem do banco de dados](docs/05-modelagem-banco.md)
- [Contrato de integração do catálogo](docs/06-contrato-integracao-catalogo.md)

## Situação do projeto

Projeto em desenvolvimento ativo. O escopo atual contempla catálogo, carrinho, integração administrativa e controles de conformidade. Funcionalidades comerciais adicionais, como pedidos, pagamentos e entregas, não devem ser consideradas concluídas.

## Autor

Ricardo Germano Dias

[GitHub](https://github.com/ricardodiass)
