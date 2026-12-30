# Gestão Inteligente de Estoque

**Da planilha operacional à análise gerencial.**

Aplicação web desenvolvida em Python para transformar planilhas de estoque em indicadores, análises interativas e relatórios gerenciais, facilitando a identificação e a priorização de excessos de estoque.

> Projeto independente e demonstrativo. Todos os dados da base disponibilizada são fictícios. A aplicação não representa um produto oficial de nenhuma empresa.



## Sobre o projeto

Analisar grandes volumes de dados operacionais pode envolver diversas etapas: organizar exportações do ERP, validar informações, calcular indicadores, identificar produtos prioritários e preparar relatórios para a gestão.

O objetivo deste projeto é simplificar esse processo, reunindo essas etapas em uma aplicação web de processamento local.

O usuário importa uma planilha Excel e, a partir dela, consegue explorar diferentes perspectivas sobre o estoque, identificar oportunidades de ação e gerar relatórios para compartilhamento.

## Funcionalidades

- **Visão executiva:** indicadores de capital excedente, venda potencial e posições em excesso.
- **Exposição por unidade:** visualização geográfica e comparação entre lojas.
- **Top produtos:** identificação dos produtos com maior representatividade no excesso.
- **Revisão de reposição:** análise de giro, saldo e movimentações recentes.
- **Exploração de itens:** filtros por unidade, comprador, gerência, fornecedor, marca e categorias.
- **Análise entre lojas:** identificação de oportunidades de remanejamento.
- **Conferência:** identificação de inconsistências e informações que precisam de revisão.
- **Relatórios:** exportação de análises em PDF, HTML e CSV.

## Como funciona

1. O usuário importa uma planilha exportada do ERP.
2. A aplicação identifica os cabeçalhos e valida os campos necessários.
3. Os dados são padronizados em um modelo interno.
4. As regras de negócio são aplicadas e os indicadores calculados.
5. As informações são apresentadas em dashboards, tabelas e gráficos.
6. Os resultados podem ser exportados em relatórios para acompanhamento gerencial.

## Flexibilidade na importação de dados

Um dos pontos importantes da arquitetura é a utilização de um modelo interno padronizado.

Isso permite adaptar a camada de importação a diferentes layouts de planilhas exportadas por ERPs.

Por exemplo, um sistema pode utilizar o campo `Código Produto`, enquanto outro utiliza `SKU` ou `ID Produto`. Esses campos podem ser associados ao mesmo atributo interno.

A adaptação considera não apenas os nomes das colunas, mas também os formatos, as unidades de medida e as regras de negócio de cada fonte.

Os sinônimos iniciais de cabeçalhos estão definidos em `estoque_web/model.py`, na estrutura `HEADER_ALIASES`.

## Arquitetura e tecnologias

O projeto utiliza uma arquitetura dividida entre processamento dos dados, camada analítica, persistência local e interface web.

```mermaid
flowchart TD
    A["Planilha ERP - XLSX"] --> B["Importação e validação"]
    B --> C["Padronização dos dados"]
    C --> D["Regras de negócio e indicadores"]
    D <--> E[("SQLite")]
    D --> F["Flask / Waitress"]
    F --> G["Frontend"]
    D --> H["Relatórios PDF / HTML / CSV"]
```

**Backend e processamento**

- Python
- Flask
- OpenPyXL
- SQLite
- Waitress

**Frontend**

- HTML
- CSS
- JavaScript

**Relatórios**

- ReportLab

**Testes**

- Pytest

### Organização do código

| Módulo                       | Responsabilidade                               |
| ---------------------------- | ---------------------------------------------- |
| `executar.py`                | Inicialização da aplicação                     |
| `estoque_web/__init__.py`    | Rotas, endpoints e integração dos componentes  |
| `estoque_web/model.py`       | Importação, validação, padronização e cálculos |
| `estoque_web/insights.py`    | Indicadores, rankings e análises               |
| `estoque_web/geography.py`   | Preparação dos dados geográficos               |
| `estoque_web/seasonality.py` | Classificação de sazonalidade                  |
| `estoque_web/pdf_report.py`  | Geração de relatórios PDF                      |

## Base demonstrativa

Para facilitar a experimentação, o projeto acompanha uma planilha com dados inteiramente sintéticos.

A demonstração simula a **Rede Horizonte Atacadista**, uma operação fictícia com nove unidades distribuídas por oito municípios do Triângulo Mineiro.

- 486 registros;
- 9 unidades fictícias;
- 54 produtos;
- 8 municípios.

Os municípios e suas posições geográficas aproximadas são reais. Empresas, unidades, pessoas, fornecedores, marcas, produtos, códigos e valores operacionais são fictícios.

O mapa utiliza coordenadas municipais aproximadas e um fundo regional ilustrativo, sem representar endereços de estabelecimentos reais.

## Critérios analíticos

A política padrão de excesso está configurada em 42 dias de estoque.

O custo excedente representa uma estimativa de capital associado ao estoque acima do limite configurado.

A venda potencial representa uma estimativa de valorização dessa parcela, não devendo ser interpretada como faturamento realizado.

As análises são instrumentos de apoio à decisão e não executam automaticamente ordens de compra, cancelamento ou transferência.

## Executando o projeto

**Requisitos:** Python 3.10 ou superior.

### Windows

1. Baixe ou clone este repositório.
2. Execute `iniciar_windows.bat`.
3. Aguarde a instalação das dependências.
4. Acesse o endereço local apresentado no terminal.
5. Importe `data/base_demonstracao_estoque.xlsx`.

Também é possível executar manualmente:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python executar.py
```

### Linux / macOS

```bash
chmod +x iniciar_linux_mac.sh
./iniciar_linux_mac.sh
```

O servidor é iniciado localmente, por padrão em `http://127.0.0.1:8050`.

### Testes automatizados

Instale o Pytest e execute:

```bash
pip install pytest
python -m pytest -q
```

## Privacidade e segurança

- Utilize somente bases fictícias ou dados autorizados.
- Não publique planilhas corporativas, bancos locais ou relatórios internos.
- Não inclua credenciais, tokens, senhas ou arquivos de configuração privados.
- Revise os arquivos antes de cada commit.

O processamento ocorre localmente na máquina em que a aplicação está executando. A aplicação não depende de APIs externas para realizar os cálculos.

## Limitações e evolução

A integração com diferentes ERPs pode exigir ajustes nos mapeamentos, formatos e regras de negócio.

A qualidade dos indicadores depende da consistência e da atualização dos dados importados.

O projeto foi desenvolvido como iniciativa independente e demonstrativa, com possibilidade de evolução para suportar novos layouts e fontes de dados.

## Licença

Este repositório ainda não possui uma licença de código aberto definida. Até que uma licença seja adicionada, os direitos autorais permanecem reservados.
