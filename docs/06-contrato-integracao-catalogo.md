# Proposta de contrato — sincronização do catálogo

**Estado:** proposta técnica alinhada ao contrato normativo do Khoda Administrativo; detalhes ainda não definidos permanecem pendentes.

## 1. Base examinada e limites conhecidos

Esta proposta foi elaborada a partir de `../loja-inteligente/docs/07-arquitetura-integracao-storefront.md`, `docs/05-modelagem-banco.md` e dos modelos e serviços atuais em `app/modules/catalog/`, `app/modules/supplier_compliance/` e `app/modules/integration_auth/`. O documento do Administrativo é a referência normativa para as rotas, payloads e formatos compartilhados; os pontos que ele deixa em aberto permanecem pendentes.

O Storefront possui modelos locais para marca, categoria, produto, variante e imagem. `BrandExternalIdentity` e `CategoryExternalIdentity` relacionam IDs externos (`source_system`, `source_id`) a UUIDs locais. Não há identidades externas persistentes para produto e variante. Também não existem campos/tabelas para a revisão de origem aplicada, hash de snapshot, sequência de comandos, idempotência, operação assíncrona, relacionamentos/ofertas de fornecedor ou disponibilidade/estoque.

Consequentemente, os endpoints e exemplos abaixo definem uma forma proposta para revisão. A interface de produto, variante, disponibilidade, idempotência e sequência depende de decisões e persistência ainda ausentes. Nenhum campo proposto deve ser entendido como já suportado pelo banco atual.

## 2. Convenções e autorização

Todos os endpoints propostos ficam sob `/api/integrations/v1/`, usam HTTPS e JSON UTF-8, e exigem `Authorization: Bearer <token>` usando o mecanismo M2M já implementado no Storefront. Esta versão não adota OAuth nem autenticação HMAC. O token não pode ser enviado em query, corpo ou cookie. Os limites operacionais de tamanho do corpo, taxa de requisições, timeout e tamanho de coleções precisam ser acordados antes da implementação. O envelope de erro descrito neste documento aplica-se somente à API de integração; não implica alteração no comportamento ou nas respostas das rotas públicas existentes.

| Escopo | Finalidade proposta | Limite local |
|---|---|---|
| `catalog:sync` | Criar/atualizar identidades externas de marca/categoria e enviar snapshot estável de produto, incluindo dados comerciais das variantes. | Não pode definir o estado `published`, publicar, aprovar fornecedor, revisar conformidade nem verificar evidências. |
| `catalog:publish` | Solicitar que o Storefront avalie a publicação local de um produto/revisão. | É uma solicitação, não uma autorização para contornar a política local. O Storefront chama seu fluxo de publicação e só publica se suas regras atuais forem satisfeitas. |
| `availability:sync` | Enviar observações de disponibilidade separadas do snapshot do produto. | Não altera snapshot, revisão, hash, preço ou estado de conformidade/publicação. A persistência de disponibilidade ainda não existe. |
| `operations:read` | Consultar operações por ID ou por `Idempotency-Key`. | Exige Bearer M2M válido e restringe a consulta ao `IntegrationClient` proprietário. É independente dos escopos de execução e precisa ser incluído futuramente na configuração de escopos permitidos. |

Uma credencial deve possuir todos os escopos exigidos pelo endpoint. Não há escopo administrativo que substitua as decisões do Storefront sobre conformidade e publicação.

## 3. Identidades externas

- IDs do Administrativo são strings externas opacas e nunca são tratados como UUIDs locais.
- Marca e categoria são resolvidas exclusivamente por `(source_system, source_id)` nas tabelas `BrandExternalIdentity` e `CategoryExternalIdentity`. Nome e slug são atributos, nunca chaves de resolução.
- SKU é um atributo comercial da variante e jamais será usado para encontrar uma entidade externa. O modelo exige SKU globalmente único e em maiúsculas; colisão de SKU é conflito de validação, não instrução para atualizar a variante existente.
- `source_system` é derivado do `IntegrationClient.code` autenticado. O payload e o caminho não aceitam namespace de origem arbitrário.
- Marca/categoria não mapeadas resultam em erro de referência não resolvida. Não criar correspondência por nome, slug ou outros atributos. A criação das próprias marcas/categorias acontece por seus endpoints explícitos abaixo.
- IDs externos persistentes devem ser mantidos para marcas, categorias, produtos e variantes. As tabelas atuais cobrem apenas marcas e categorias; identidades de produto e variante precisam ser implementadas antes de seu upsert ou da associação de disponibilidade. UUID local no payload do Administrativo e fallback por SKU não são soluções aceitas.

Os modelos de identidade existentes limitam `source_system` a 100 caracteres e `source_id` a 255; ambos não podem ser vazios após `trim`. As constraints também permitem apenas uma identidade do mesmo sistema por marca/categoria local e uma entidade local por par sistema/ID externo. A política para IDs externos sensíveis a caixa, espaços e Unicode precisa ser definida; a proposta é preservar o ID como recebido e não normalizá-lo para procurar entidades.

## 4. Endpoints de catálogo propostos

Os caminhos seguem `/api/integrations/v1/`. Toda operação mutável, inclusive `DELETE`, requer exclusivamente o cabeçalho HTTP `Idempotency-Key` e o escopo indicado. A chave não deve ser duplicada no payload JSON, query string ou caminho.

Os valores de `product_sequence` nos exemplos de produto são ilustrativos. Marcas e categorias usam, respectivamente, `brand_sequence` e `category_sequence`. Os três fluxos são independentes, contíguos, começam em `1` e são identificados por `(source_system, source_id)`.

### 4.1 Criar/atualizar marca

`PUT /api/integrations/v1/brands/{source_brand_id}` — `catalog:sync`

Corpo proposto:

```json
{
  "schema_version": "1.0",
  "operation": "catalog_sync",
  "brand_sequence": 1,
  "name": "Nike",
  "slug": "nike",
  "is_active": true
}
```

`source_brand_id` identifica a marca no Administrativo e é representado como string. `brand_sequence` é inteiro positivo e obrigatório. `name` é obrigatório, não vazio e limitado a 120 caracteres. `slug` é obrigatório, enviado pelo Administrativo, em minúsculas e limitado a 140 caracteres. `is_active` é booleano e deve ser enviado explicitamente.

A marca é localizada exclusivamente pela identidade externa. O slug não é chave de identidade. Colisão com outra marca resulta em `409 Conflict`, sem associação automática.

### 4.2 Criar/atualizar categoria

`PUT /api/integrations/v1/categories/{source_category_id}` — `catalog:sync`

Exemplo de categoria raiz:

```json
{
  "schema_version": "1.0",
  "operation": "catalog_sync",
  "category_sequence": 1,
  "name": "Calçados",
  "description": "Tênis, sapatos e botas",
  "parent": null,
  "is_active": true
}
```

Exemplo de categoria filha:

```json
{
  "schema_version": "1.0",
  "operation": "catalog_sync",
  "category_sequence": 1,
  "name": "Tênis",
  "description": "Tênis esportivos e casuais",
  "parent": {
    "source_id": "category:12"
  },
  "is_active": true
}
```

`source_category_id` identifica a categoria no Administrativo e é representado como string. `category_sequence` é inteiro positivo e obrigatório. `name` é obrigatório, não vazio e limitado a 120 caracteres. `description` é opcional e aceita `null`. `parent` é obrigatório: `null` representa uma categoria raiz; caso contrário, contém o ID externo da categoria pai. `is_active` é booleano e deve ser enviado explicitamente.

A categoria pai precisa estar previamente sincronizada e possuir identidade externa no mesmo `source_system`. Não se permite resolver relações por nome ou slug. Referências não mapeadas e hierarquias cíclicas são rejeitadas.

Uma categoria recebida com `is_active=false` permanece mapeada e não é apagada. Uma categoria ativa não pode possuir pai inativo. Produtos associados a uma categoria inativa ou a qualquer ancestral inativo não são elegíveis para publicação. A reativação exige sincronização explícita com a próxima `category_sequence`; ela não publica produtos automaticamente. A decisão de publicação continua sob responsabilidade da Storefront.


O payload não envia `slug` de categoria. A Storefront gera esse valor na criação, usando a regra versionada `khoda-category-slug-v1`: normalização Unicode NFKD, remoção de marcas combinantes, conversão para ASCII, letras minúsculas e substituição de sequências não alfanuméricas por hífen. O resultado é limitado a 140 caracteres. Slug vazio após a normalização impede a criação.

Nas atualizações, o slug existente é preservado, mesmo quando o nome muda, para manter URLs estáveis. Colisão na criação resulta em `409 Conflict`, sem geração automática de sufixos.

A origem `source_system` é derivada do cliente M2M autenticado. A identidade externa é formada pelo `source_id` do caminho. Reutilizar uma identidade já vinculada a outro registro ou tentar associar um registro local a outra identidade do mesmo sistema resulta em conflito.

A sincronização do registro, da identidade externa, do cursor de sequência e do resultado idempotente deve ser atômica. Marcas e categorias são sincronizadas explicitamente, antes de serem referenciadas nos snapshots de produtos.

### 4.3 Enviar snapshot de produto

`PUT /api/integrations/v1/products/{source_product_id}` — `catalog:sync`

Corpo proposto:

```json
{
  "schema_version": "1.0",
  "snapshot_hash_version": "khoda-product-snapshot-v1",
  "operation": "catalog_sync",
  "product_sequence": 18,
  "snapshot_sha256": "<sha256-hex>",
  "source": {
    "product_id": "product-123",
    "revision": 4,
    "updated_at": "2026-11-11T15:30:00Z"
  },
  "product": {
    "name": "Tênis de exemplo",
    "short_description": "Descrição curta",
    "description": "Descrição completa",
    "brand": {"source_id": "brand:khoda-01"},
    "category": {"source_id": "category:42"},
    "supplier_relationships": [
      {
        "source_id": "product-supplier:123:77",
        "supplier": {"source_id": "supplier:77"},
        "is_active": true,
        "variant_offers": [
          {
            "variant_source_id": "variant:456",
            "offer_source_id": "supplier-offer:456:77",
            "offer_type": "direct_fulfillment",
            "is_active": true,
            "supplier_sku": "REF-ABC-38",
            "lead_time_days": 5
          }
        ]
      }
    ],
    "variants": [
      {
        "source_id": "variant:456",
        "sku": "TENIS-38-PRETO",
        "size": {"system": "BR", "value": "38"},
        "color": "Preto",
        "fulfillment_mode": "SUPPLIER_DIRECT",
        "price": {"amount": "299.90", "currency": "BRL"},
        "compare_at_price": null,
        "is_active": true
      }
    ],
    "images": [
      {
        "source_id": "image:9001",
        "alt_text": "Tênis preto visto de frente",
        "sort_order": 0,
        "is_primary": true,
        "media_type": "image/webp",
        "size_bytes": 248731,
        "sha256": "<sha256-hex>"
      }
    ]
  }
}
```

O caminho `{source_product_id}` deve corresponder a `source.product_id`; a origem não aparece no caminho nem é selecionável no payload. O objeto principal é `product`, não `snapshot`. `product_sequence` é obrigatório e inteiro positivo; `source.revision` é gerada pelo Administrativo; `snapshot_sha256` fica na raiz do comando. O objeto `product` representa o estado comercial completo, não um patch. O Storefront gera o slug localmente e o payload não contém slug. Campos ausentes ou nulos e a semântica de listas vazias precisam ser acordados. O produto referencia marca/categoria por `source_id`; variantes e ofertas usam identidades externas persistentes, nunca SKU como chave. O snapshot não inclui UUID local, estado/publicação, revisão, hash, conformidade ou dados de evidência.

O Administrativo incrementa `source.revision` somente quando o conteúdo comercial do snapshot muda. O Storefront persiste a última revisão aplicada, recalcula SHA-256 e compara o resultado com `snapshot_sha256` antes de aplicar o produto. Revisões anteriores à última aplicada são rejeitadas; conteúdo diferente para a mesma revisão também é rejeitado. Revisão e sequência são independentes: todo comando administrativo → Storefront consome `product_sequence`, enquanto a revisão muda somente quando o snapshot comercial muda.

A canonicalização usa `khoda-product-snapshot-v1`, identificada pelo campo obrigatório `snapshot_hash_version`, separado de `schema_version`. O SHA-256 é calculado exclusivamente sobre o objeto `product`.

Regras normativas:
- Objetos: ordenar recursivamente as chaves em ordem lexicográfica Unicode.
- JSON compacto: `ensure_ascii=False`, `sort_keys=True`, `separators=(",", ":")` e `allow_nan=False`.
- Codificação UTF-8, sem normalização Unicode.
- Arrays preservam exatamente a ordem recebida.
- Tipos aceitos: objeto com chaves string, array, string, inteiro, booleano e `null`.
- `float`, `Decimal` como objeto Python, tuplas e outros tipos não JSON são proibidos. Decimais comerciais trafegam como strings.
- SHA-256 em hexadecimal minúsculo, com 64 caracteres.

Strings são preservadas literalmente. Assim, `38` e `38.00` como strings produzem hashes diferentes. Cada campo decimal deve ter representação textual validada igualmente pelos dois schemas. O hash exclui o envelope, `snapshot_hash_version`, `schema_version`, `operation`, `product_sequence`, `snapshot_sha256`, `source.revision`, timestamps do envelope, disponibilidade, UUIDs locais, URLs temporárias e dados de auditoria.

Limites e validações derivados dos modelos atuais:

| Campo | Regra conhecida no Storefront |
|---|---|
| `name` | Obrigatório, não vazio, até 180 caracteres. |
| `slug` | Campo local, obrigatório, até 200 caracteres, minúsculo e único; é gerado pelo Storefront e não vem no payload de produto. |
| `short_description` | Opcional, até 280 caracteres. |
| `description` | Opcional, `Text`, sem limite declarado no modelo. |
| `product.brand.source_id`, `product.category.source_id` | Necessários para resolver marcas/categorias já mapeadas; nunca substituir por nome/slug. |
| `variants[].source_id` | Identidade externa persistente da variante; precisa de persistência/mapeamento ainda não existente. |
| `variants[].sku` | Até 80 caracteres, obrigatório, não vazio, maiúsculo e globalmente único. Não serve de chave de identidade. |
| `variants[].size.system` | Um de `BR`, `US`, `EU`, `UK`. |
| `variants[].size.value` | Decimal positivo, precisão local `Numeric(5,2)`. O contrato administrativo envia string decimal. |
| `variants[].color` | Até 60 caracteres; o modelo não declara enum nem constraint de não vazio. |
| `variants[].price.amount` | Decimal positivo, `Numeric(12,2)`, enviado como string decimal. |
| `variants[].price.currency` | Código de moeda; restringir a `BRL` até haver suporte multi-moeda aprovado. |
| `variants[].compare_at_price` | Opcional; o formato pareado `{amount, currency}` segue o contrato administrativo. Se presente, não pode ser menor que o preço vigente. |
| `variants[].is_active` | Booleano, padrão local `true`. Não equivale a disponibilidade/estoque. |

O modelo atual não possui `variants[].source_id` mapeável. Esse campo só poderá ser aceito após implementar a identidade externa persistente de variante. O contrato não pode usar SKU como substituto. A identidade externa persistente de produto também precisa ser implementada para resolver `{source_product_id}`.

O manifesto estável de imagem contém identidade externa, `size_bytes`, SHA-256, `media_type`, ordem, `is_primary` e `alt_text`; sua persistência/importação e identidade de ativo ainda precisam ser implementadas. Autorização temporária de transferência (`read_url`, `expires_at`) trafega em envelope separado ligado à operação/imagem, nunca no snapshot, no hash ou como `storage_key`. O Storefront deve copiar a imagem para armazenamento sob sua governança, validar host/HTTPS, impedir SSRF e redirecionamentos inseguros, conferir tipo real, dimensões, tamanho e checksum, e não registrar URLs assinadas. Renovar URL reutiliza a mesma operação, sequência e chave idempotente. O caminho/endereço final do envelope de transferência ainda precisa ser definido; não aceitar URLs arbitrárias como se fossem `storage_key`.

Envelope de transferência ilustrativo conforme o contrato Administrativo:

```json
{
  "operation_id": "<operation-id>",
  "product_sequence": 18,
  "image_transfers": [
    {
      "image_source_id": "image:9001",
      "read_url": "https://storage.example.com/signed-temporary-object-url",
      "expires_at": "2026-11-11T15:35:00Z"
    }
  ]
}
```

O upsert de produto deve usar a identidade externa persistida; nunca deve procurar produto por nome, slug ou SKU.

`GET /api/integrations/v1/products/{source_product_id}` — `catalog:sync` — consulta o cadastro aplicado, revisão, estado público e resultado de publicação. A autenticação/escopo não substitui a verificação da origem autenticada e da identidade externa.

### 4.4 Solicitar publicação

`POST /api/integrations/v1/products/{source_product_id}/publication-requests` — `catalog:publish`

Corpo proposto:

```json
{
  "product_sequence": 19,
  "expected_revision": 4
}
```

É uma intenção de publicação vinculada à revisão do snapshot, não um comando para gravar `status = published`. O Storefront valida localmente a existência de origem comercial elegível, fornecedor aprovado, avaliação de conformidade aprovada/válida e evidências verificadas, como já exige `publish_product`. As evidências e decisões de conformidade permanecem exclusivamente no Storefront.

O modelo atual ainda não possui `revision` ou identidade externa para resolver o produto. A resposta quando a publicação não for autorizada por conformidade, os estados transitórios locais e se uma solicitação pode ser assíncrona precisam ser acordados. Não criar fornecedor, `ProductSupplier`, aprovação ou evidência a partir do payload administrativo: `ProductSupplier` exige associação e usuário local responsável.

`POST /api/integrations/v1/products/{source_product_id}/unpublication-requests` — `catalog:publish`. Corpo proposto: `{"product_sequence":20}`. A retirada é um comando explícito, preserva cadastro, vínculos necessários a pedidos e histórico, e não equivale a exclusão. Sua resposta/status de negócio deve indicar `unpublished` ou operação pendente, conforme o resultado.

Retirada de um vínculo e de uma oferta são operações independentes, sequenciadas e idempotentes, sem apagar identidades nem outras origens:

- `DELETE /api/integrations/v1/products/{source_product_id}/supplier-links/{source_supplier_link_id}` — `catalog:sync`.
- `DELETE /api/integrations/v1/products/{source_product_id}/supplier-offers/{source_offer_id}` — `catalog:sync`.

Cada `DELETE` leva `product_sequence` no corpo JSON e `Idempotency-Key` no cabeçalho. O formato de corpo para esses comandos sem entidade restante a representar ainda precisa ser confirmado; não incluir a chave idempotente no JSON.

## 5. Disponibilidade separada do snapshot

Endpoint proposto: `PUT /api/integrations/v1/products/{source_product_id}/availability` — `availability:sync`. A operação requer `product_sequence` e `Idempotency-Key`, como todo comando administrativo → Storefront. O payload segue o envelope `schema_version`, `operation: "availability_sync"`, sequência e referência `source` do contrato Administrativo.

O contrato administrativo distingue os modos de disponibilidade:

| Modo | Informação enviada ao Storefront |
|---|---|
| `OWN_STOCK` | Somente o estado `in_stock` ou `out_of_stock`; nunca quantidades físicas. |
| `SUPPLIER_DIRECT` | Confirmações individuais por oferta, com `offer_source_id` e `availability_confirmation`: `status`, `checked_at`, `valid_until` e `source_reference_id` opcional. Os status definidos são `available` e `unavailable`. |

Exemplo conforme o contrato Administrativo:

```json
{
  "schema_version": "1.0",
  "operation": "availability_sync",
  "product_sequence": 19,
  "source": {"product_id": "product-123", "revision": 4},
  "variants": [
    {
      "source_id": "variant:456",
      "fulfillment_mode": "SUPPLIER_DIRECT",
      "offers": [
        {
          "offer_source_id": "supplier-offer:456:77",
          "availability_confirmation": {
            "status": "available",
            "checked_at": "2026-11-11T15:20:00Z",
            "valid_until": "2026-11-11T15:50:00Z",
            "source_reference_id": "CONF-2026-000184"
          }
        }
      ]
    },
    {
      "source_id": "variant:457",
      "fulfillment_mode": "OWN_STOCK",
      "availability": {"status": "out_of_stock"}
    }
  ]
}
```

Não transmitir quantidades físicas de estoque. Reserva de estoque próprio é uma operação separada no sentido Storefront → Administrativo e não faz parte desta operação de entrada. O comando referencia `source.revision` para validar as identidades estáveis de variantes/ofertas, não altera revisão/hash e não inclui `snapshot_sha256`.

O Storefront não possui modelo de disponibilidade/estoque, mapeamento externo de variante, nem persistência de `supplier_relationships` ou `variant_offers`. As estruturas do snapshot devem preservar `supplier_relationships`, `variant_offers`, `offer_type` e `fulfillment_mode` conforme o contrato Administrativo; essa persistência ainda precisa ser implementada. `OWN_STOCK` e `SUPPLIER_DIRECT` não são equivalentes a esses relacionamentos nem a estados de atividade da variante.

Essa operação usa fluxo e dados próprios: não altera hash ou revisão do snapshot, preço, atributos da variante nem estado de publicação/conformidade. `replenishment` (reposição de estoque) e `direct_fulfillment` (atendimento direto pelo fornecedor) são modalidades distintas e não podem ser confundidas. As definições de negócio e os campos de persistência necessários continuam pendentes.

### Reserva de estoque próprio — chamadas futuras Storefront → Administrativo

O Storefront não é autoridade do saldo `OWN_STOCK`. Antes de concluir compra, deverá chamar a API M2M do Administrativo; as rotas abaixo pertencem ao receptor Administrativo, ainda não implementado neste projeto. O Administrativo valida os IDs externos e reserva o saldo atomicamente. A credencial do Storefront e os escopos exigidos pelo receptor Administrativo são separados dos escopos aceitos pelo Storefront e permanecem pendentes.

| Método e rota futura | Uso |
|---|---|
| `POST /api/integrations/v1/inventory/reservations` | Solicitar reserva de estoque próprio. |
| `POST /api/integrations/v1/inventory/reservations/{reservation_id}/confirm` | Confirmar/consumir uma reserva válida. |
| `DELETE /api/integrations/v1/inventory/reservations/{reservation_id}` | Liberar reserva abandonada ou rejeitada. |
| `GET /api/integrations/v1/inventory/reservations/by-idempotency-key` | Reconciliar timeout usando o cabeçalho `Idempotency-Key`. |

Payload futuro conhecido para solicitar uma reserva:

```json
{
  "source_product_id": "product-123",
  "source_variant_id": "variant:456",
  "quantity": 1,
  "expires_at": "2026-11-11T16:00:00Z"
}
```

Enviar `Idempotency-Key` no cabeçalho para criação, confirmação, liberação e reconciliação. A resposta de criação informa `reserved` ou `rejected`; quando reservada, inclui ID e validade. Timeout exige consulta/repetição com a mesma chave, nunca uma reserva paralela. O formato do corpo de confirmação, a associação ao pedido, os estados de cancelamento/expiração e o contrato final de reconciliação ainda precisam ser definidos; não presumir campos adicionais. Reserva confirmada é requisito para concluir compra `OWN_STOCK`; saldo sincronizado não a substitui. `SUPPLIER_DIRECT` não usa reserva de estoque próprio.

## 6. Idempotência, sequência e revisão

### 6.1 Idempotência antes da sequência

Toda operação mutável (`PUT`, `POST` ou `DELETE`) exige `Idempotency-Key`, opaca e estável durante as tentativas da mesma operação. A identidade idempotente pertence ao cliente M2M lógico autenticado, não à credencial individual. A persistência deve guardar a chave, o fingerprint semântico, o estado e a resposta terminal ou o vínculo para uma operação pendente.

O fingerprint considera, no mínimo, o método HTTP, a operação/endpoint, o recurso externo, a origem autenticada (`IntegrationClient`/`source_system`) e o payload semântico canônico. Também inclui o campo de sequência aplicável ao comando: `brand_sequence`, `category_sequence` ou `product_sequence`. A canonicalização do fingerprint precisa ser identificável e versionada.

URLs assinadas, tokens de autorização e prazos de expiração de transferência são voláteis e não integram o fingerprint. Sua renovação não cria nova operação nem altera a chave ou a sequência original.

A consulta da chave idempotente ocorre antes de qualquer bloqueio ou validação sequencial. Mesma chave e mesmo fingerprint reproduzem o resultado gravado ou, para uma operação assíncrona pendente, o mesmo `202`, `operation_id` e estado. Mesma chave com fingerprint diferente retorna `409 idempotency_key_reused`.

Para uma chave nova, sua reserva provisória e a validação do sequenciamento aplicável devem participar da mesma transação. Comandos rejeitados por sequência inválida não consomem sequência nem gravam resultado terminal de idempotência. `sequence_gap` permite repetir a mesma requisição, com a mesma chave e fingerprint, após a aceitação da sequência anterior. `stale_sequence` exige um novo comando com a sequência esperada e uma nova chave. `sequence_in_progress`, aplicável ao fluxo assíncrono de produto, também exige rollback da reserva provisória.

`Idempotency-Key` ausente, vazia ou inválida deve resultar em `400 Bad Request`, com código `idempotency_key_required` ou `idempotency_key_invalid`, respectivamente. A requisição não é registrada. Gramática, tamanho máximo, caracteres permitidos, retenção de chaves e respostas e prazo para repetição ainda precisam ser acordados. Colisões concorrentes da mesma chave devem ser resolvidas por constraint única e transação; a requisição perdedora relê e reproduz o resultado ou estado pendente do vencedor.

### 6.2 Sequência monotônica e atômica

Existem três fluxos independentes de sequência:

- `brand_sequence`: comandos de uma marca.
- `category_sequence`: comandos de uma categoria.
- `product_sequence`: comandos de um produto.

Cada fluxo é identificado pelo par `(source_system, source_id)`, é contíguo e começa em `1`. A sequência de uma entidade não altera nem consome a sequência de outra entidade. A origem é derivada do cliente M2M autenticado.

Para marcas e categorias, cada novo upsert deve apresentar a próxima sequência esperada. Esses comandos são síncronos na primeira versão. A Storefront persiste o cursor junto com a alteração do registro, a identidade externa e o resultado idempotente, na mesma transação. Em caso de falha ou rollback, a sequência não é consumida. Como não há processamento assíncrono nesse fluxo inicial, `last_received_sequence` e `last_completed_sequence` avançam juntos quando o comando termina com sucesso.

Para o fluxo de produto, `next_expected_sequence` é o próximo número a aceitar, equivalente a `last_received_sequence + 1`. `last_received_sequence` avança quando um comando válido é aceito; `last_completed_sequence` avança somente quando a operação alcança um resultado terminal confirmado. Cada comando de produto aceito consome exatamente um número, inclusive snapshot sem alteração de conteúdo e comando de disponibilidade. Repetição idempotente não consome nova sequência.

Após consultar a idempotência, a Storefront serializa o acesso ao cursor correspondente. Para marcas e categorias, compara a sequência recebida com `next_expected_sequence`:

- Recebida menor: rejeitar com `409 stale_sequence`.
- Recebida igual: processar o comando.
- Recebida maior: rejeitar com `409 sequence_gap`, incluindo `next_expected_sequence` na resposta.

Para produto, a Storefront também verifica se existe operação assíncrona anterior pendente ou não reconciliada. Se existir, rejeita novo comando com `409 sequence_in_progress`, sem consumir sequência. Não havendo operação bloqueadora, aplica as mesmas comparações de sequência.

`sequence_gap` não consome sequência nem registra resultado terminal de idempotência. Após a aceitação do comando anterior, a mesma requisição pode ser repetida com a mesma chave e fingerprint. `stale_sequence` exige um novo comando, com a sequência esperada e uma nova chave idempotente. `sequence_in_progress` também não consome sequência e permite repetir a requisição original após a conclusão ou reconciliação da operação pendente.

Para comandos de produto com resultado síncrono terminal, aplicação, resultado idempotente e avanço dos cursores ocorrem atomicamente. Resultados terminais de negócio `blocked` e `awaiting_compliance` também consomem a sequência, mesmo quando a publicação não ocorre. Uma nova tentativa explícita é outro comando, com nova chave e nova sequência.

Para um `202`, a transação grava a operação pendente, a chave idempotente e a reserva durável da sequência, avançando `last_received_sequence`, mas mantendo `last_completed_sequence` até o resultado terminal. A reserva bloqueia comandos posteriores do mesmo fluxo de produto até conclusão ou reconciliação. Ao concluir, grava-se o resultado terminal e avança-se `last_completed_sequence`.

Em concorrência pelo mesmo número, apenas uma requisição pode avançar o cursor. A outra recebe `stale_sequence`, `sequence_gap` ou replay idempotente, conforme o caso. Uma sequência reservada por resposta `202` não pode ser liberada nem reutilizada sem conclusão ou reconciliação explícita.

A criação concorrente do primeiro cursor de qualquer entidade também precisa ser serializada. A implementação deve utilizar persistência transacional e constraint única para impedir dois cursores para o mesmo `(source_system, source_id)`. O mecanismo deve funcionar também quando o fluxo ainda não possui registro de sequência.

### 6.3 Revisão e hash do snapshot

`revision` deve representar apenas mudanças do conteúdo comercial canônico do snapshot estável. O hash não pode depender acidentalmente dos UUIDs internos atribuídos pelo Storefront. Referências a marca, categoria, produto ou variante devem ser representadas no conteúdo canônico por identidades externas estáveis e atributos de negócio, não pelo UUID local resultante da resolução. Campos internos, timestamps de persistência, `product_sequence`, revisão, disponibilidade e dados de auditoria não integram o hash.

O Administrativo atribui a revisão inicial e incrementa `source.revision` somente quando o conteúdo comercial muda; conteúdo equivalente preserva revisão. O Storefront persiste a última revisão aplicada e o hash correspondente, sem gerar ou incrementar a revisão de origem. Rejeita revisão anterior à última aplicada e conteúdo diferente associado à mesma revisão. Ambos os sistemas calculam SHA-256 sobre o conteúdo comercial canonicalizado. A canonicalização segue `khoda-product-snapshot-v1`, conforme as regras da seção 4.3. A representação decimal textual de cada campo ainda deve ser padronizada e validada igualmente pelos dois sistemas.

Comando novo aceito com snapshot idêntico ainda avança `product_sequence`, mas não muda `revision` nem hash. Disponibilidade nunca participa do hash/revisão. `product_sequence`, `revision`, `snapshot_hash` e histórico não existem nos modelos atuais.

Decisão necessária: quando um snapshot alterar um produto local já publicado, definir se a publicação é mantida, suspensa ou volta para revisão local. O contrato não deve deixar o Administrativo definir o status e a regra final deve preservar avaliação local de conformidade/publicação.

## 7. Operações assíncronas (HTTP 202)
Se um comando responder `202 Accepted`, a Storefront deverá persistir atomicamente a identidade idempotente, o fingerprint semântico, a operação pendente e a reserva da posição de sequenciamento antes de confirmar a resposta. A operação ficará vinculada ao `IntegrationClient` lógico autenticado que a criou. Essa persistência ainda precisa ser implementada.

`pending` significa operação aceita que ainda está em processamento na Storefront. A posição de sequenciamento permanece reservada e comandos posteriores do mesmo fluxo ficam bloqueados até a conclusão ou reconciliação. Para comandos de produto, `last_received_sequence` avança uma única vez na aceitação e `last_completed_sequence` somente após resultado terminal confirmado. Uma repetição idempotente não cria outra operação, não reserva novamente a posição e não avança o cursor. Os cursores e a sequência `product_sequence` aplicam-se ao fluxo de produto; o sequenciamento de marcas e categorias possui cursor próprio, conforme a seção 6.2.

`failed` descreve falha de uma tentativa técnica, não conclusão da operação. `reconciliation_required` é estado de controle local do Administrativo quando o resultado remoto é desconhecido; não é um estado que a Storefront deva declarar sem conhecê-lo. Enquanto houver incerteza, o Administrativo mantém a posição reservada e bloqueia comandos posteriores. O retry utiliza a mesma operação e `Idempotency-Key`, além dos metadados de sequenciamento originalmente atribuídos: exatamente a mesma `product_sequence` para produto e a mesma `brand_sequence` ou `category_sequence` originalmente atribuída.

`blocked` e `awaiting_compliance` são resultados terminais de negócio informados pela Storefront. Ambos consomem a posição de sequenciamento aplicável e seu resultado deve ser persistido para replay idempotente, tanto em respostas síncronas quanto assíncronas. Uma nova tentativa de negócio após corrigir a causa é outro comando, com nova `Idempotency-Key` e nova posição de sequenciamento aplicável. Falhas técnicas não podem ser convertidas automaticamente nesses resultados nem liberar a posição.

Resposta ilustrativa de uma operação assíncrona de produto: `{"operation_id":"opaque-id","product_sequence":20,"state":"pending"}`.

As consultas de operação propostas são:

1. `GET /api/integrations/v1/operations/by-idempotency-key`, usando `Idempotency-Key` exclusivamente no cabeçalho como critério de busca.
2. `GET /api/integrations/v1/operations/{operation_id}`, para consultar uma operação cujo ID já seja conhecido.

Na implementação FastAPI, a rota estática `/operations/by-idempotency-key` deve ser registrada antes da rota parametrizada `/operations/{operation_id}`. Isso evita que `by-idempotency-key` seja interpretado como valor de `operation_id`.

Ambas as consultas exigem autenticação Bearer M2M válida e o escopo `operations:read`, independentemente do escopo usado para executar o comando. A operação só pode ser consultada pelo cliente M2M proprietário (`IntegrationClient` lógico) ao qual pertence. Conhecer o `operation_id` ou a chave não concede acesso. A inclusão de `operations:read` na configuração de escopos permitidos da Storefront é requisito anterior à implementação dessas consultas.

Uma resposta `200 OK` informa o estado atual conhecido ou o resultado terminal. `404 Not Found` na consulta por `operation_id` significa que a operação não foi localizada. Na consulta por `Idempotency-Key`, significa somente que nenhum registro foi encontrado naquele instante: não prova que o comando não foi aceito nem autoriza liberar a posição de sequenciamento.

Após esse `404` por chave, o Administrativo deve reenviar o comando original com o mesmo método, rota, payload semântico e `Idempotency-Key`, além dos metadados de sequenciamento originalmente atribuídos quando aplicável. Para comandos de produto, deve repetir exatamente a mesma `product_sequence`; para marcas e categorias, deve repetir exatamente a sequência originalmente atribuída. O retry depende da deduplicação atômica exigida do receptor. Mesma chave e mesmo fingerprint devem retornar a operação existente ou seu resultado original; mesma chave com fingerprint diferente resulta em `409 Conflict`.

A Storefront ainda não possui infraestrutura persistente de operações em background, cursores de sequência ou deduplicação atômica para esse fluxo. Consultas, persistência, autorização, replay e reconciliação descritos nesta seção são requisitos de implementação futura, não funcionalidades já disponíveis.

### Critérios de aceite para testes HTTP futuros

- A consulta estática por `by-idempotency-key` chama o serviço de busca por chave e nunca encaminha esse texto como `operation_id`.
- A consulta parametrizada chama o serviço de busca por `operation_id`.
- A consulta por chave sem o cabeçalho `Idempotency-Key` retorna erro apropriado e não cai na rota parametrizada.
- Ambas as consultas exigem Bearer M2M válido e `operations:read`.
- Um cliente M2M não consegue consultar operação pertencente a outro cliente.
- Repetir a mesma operação com chave e fingerprint iguais retorna a operação existente ou o resultado original.
- Reutilizar a chave com fingerprint diferente retorna `409`.
- Retry de produto reutiliza exatamente a mesma `product_sequence`, sem avançar novamente os cursores.
- Falha técnica e timeout ambíguo não liberam a posição nem permitem processar comandos posteriores sem reconciliação.

## 8. Respostas propostas

Sucesso síncrono de sincronização de produto usa o envelope do contrato Administrativo. Criação pode retornar `201 Created`; atualização retorna `200 OK`. Outras operações de atualização e replays cujo resultado original foi `200` usam `200 OK`. Um replay sempre reproduz exatamente status e corpo do resultado original; portanto, replay de criação originalmente respondida com `201` repete esse status/corpo.

```json
{
  "source": {"product_id": "product-123", "revision": 4},
  "storefront": {
    "product_id": "<uuid-local>",
    "slug": "tenis-exemplo",
    "catalog_status": "draft"
  },
  "result": "synced",
  "sequence": {"received": 18, "completed": 18},
  "publication": {"status": "not_requested"},
  "received_at": "2026-11-11T15:30:02Z"
}
```

Não retornar token ou segredo. UUID local pode ser omitido; o Administrativo deve continuar referindo-se a IDs externos.

Todas as respostas de erro da API de integração, inclusive 401, 403 e 422, devem usar o mesmo envelope. O código e a mensagem de autenticação 401 devem ser genéricos e não distinguir credencial ausente, desconhecida, expirada, revogada ou cliente inativo. Uma indisponibilidade da configuração/serviço de autenticação (por exemplo, keyring M2M indisponível) retorna `503 Service Unavailable`, também com mensagem genérica e sem detalhes de segredo. Esse contrato não altera nem presume alterações no envelope ou comportamento das rotas públicas existentes.

Envelope de erro conforme o contrato Administrativo:

```json
{
  "error": {
    "code": "sequence_gap",
    "message": "A sequência informada não é a próxima esperada.",
    "retryable": true,
    "details": [{"field": "product_sequence", "reason": "gap"}]
  },
  "request_id": "<uuid-de-rastreio>"
}
```

| HTTP | Códigos representativos | Tratamento do chamador |
|---|---|---|
| 400 | JSON/cabeçalho malformado, `idempotency_key_required`, `idempotency_key_invalid` | Corrigir a requisição; pedido não registrado e sequência não consumida. |
| 401 | `invalid_integration_credential` (credencial ausente/inválida/expirada/revogada/cliente inativo) | Não tentar inferir qual condição ocorreu; renovar/solicitar credencial por canal operacional. |
| 403 | escopo insuficiente | Solicitar concessão do escopo correto. |
| 404 | recurso ou operação inexistente | Corrigir o identificador consultado. Referência externa não mapeada não usa 404. |
| 409 | `idempotency_key_reused`, `stale_sequence`, `sequence_gap`, `sequence_in_progress`, colisão de slug/SKU/identidade, revisão incompatível | Seguir a semântica do código: `sequence_gap` e `sequence_in_progress` permitem repetir com a mesma chave após resolver a condição; para os demais, reconciliar estado e seguir a resposta. |
| 422 | payload bem formado mas inválido para o domínio, inclusive referência externa de marca/categoria/produto/variante/fornecedor não mapeada ou hash divergente | Corrigir o payload ou criar o mapeamento explícito; nunca fazer fallback por nome, slug ou SKU. |
| 503 | `integration_auth_unavailable` | Falha genérica de disponibilidade/configuração da autenticação; repetir conforme política após restabelecimento, sem expor detalhes internos. |

Todos os códigos de status de erro da tabela usam o envelope comum com `error.code`, `error.message`, `error.retryable`, `error.details` e `request_id`. `details` pode ser uma lista vazia quando não houver detalhes acionáveis. `retryable` será `true` somente quando a repetição, conforme a mesma chave/operação, for segura. Os nomes/códigos específicos e o formato de `Retry-After` permanecem pendentes quando não definidos no contrato de referência. Erros não devem incluir tokens, peppers, stack traces ou dados de conformidade/evidência que o Administrativo não deve controlar.

Para `sequence_gap` e `sequence_in_progress`, o envelope indica erro transitório; não se grava resultado terminal de idempotência e a reserva provisória da chave é revertida. Após resolver a condição, repetir a mesma requisição com a mesma chave e fingerprint é permitido. Para `idempotency_key_reused`, ou se o método/operação, o recurso, o conteúdo ou a sequência forem alterados, usar uma nova chave conforme a semântica descrita na seção 6.1. Esta regra específica não redefine a idempotência dos demais erros.

Criação retorna `201 Created` quando aplicável; atualização e replay de resultado originalmente `200` retornam `200 OK`. Todo replay reproduz o status e o corpo originais sem reaplicar. Uma operação aceita e ainda pendente usa `202 Accepted`; enquanto estiver pendente, uma repetição idêntica devolve o mesmo `operation_id` e estado. Após o estado terminal, a repetição devolve o resultado terminal persistido, sem reexecutar.

## 9. Decisões e confirmações bloqueadoras

1. Quais são formatos, caixa, normalização e limites reais dos IDs externos de marca, categoria, produto, variante, fornecedor e ativos?
2. Como persistir identidades externas de produto e variante? Isso é necessário para upsert e disponibilidade; confirmar se também haverá identidades de fornecedor/imagem. SKU não é chave de integração.
3. Como persistir e serializar atomicamente os três cursores (`brand_sequence`, `category_sequence` e `product_sequence`), cada qual por `(source_system, source_id)`, com início em `1`, mantendo idempotência e recuperação de falhas? O escopo e as regras de sequência estão definidos; a persistência e a serialização dos cursores são requisitos de implementação.
4. O snapshot é substituição completa? Omissão/null e lista vazia significam apagar, desativar ou preservar? Como tratar variante removida?
5. Para marcas, definir a política de alteração do slug enviado pelo Administrativo, eventuais redirecionamentos de URLs e os efeitos da desativação sobre produtos já publicados. A regra de slug de categoria `khoda-category-slug-v1`, sua preservação nas atualizações e a desativação por `is_active=false` já estão definidas.
6. Quais regras administrativas regem imagens, upload, armazenamento privado, alt text e identidade de ativo?
7. Como persistir e mapear ofertas/variantes para aplicar as confirmações individuais `SUPPLIER_DIRECT`, e quais políticas operacionais adicionais regem validade, expiração e agregação? Os campos do payload e os estados `available`/`unavailable` estão definidos no contrato Administrativo. `OWN_STOCK` continua limitado a `in_stock`/`out_of_stock`; reserva de estoque próprio é fluxo separado Storefront → Administrativo.
8. Implementar e validar a distinção contratual: `replenishment` identifica aquisição/reposição de estoque próprio; `direct_fulfillment` identifica oferta candidata a atendimento direto ao cliente. Não tratar os tipos como equivalentes nem permitir que oferta de reposição atenda diretamente ao cliente.
9. Qual a representação decimal textual canônica de cada campo e qual a política de mudança de snapshot em produto já publicado? A canonicalização está definida como `khoda-product-snapshot-v1`; a representação textual dos decimais permanece pendente.
10. Quais comandos podem ser assíncronos, como consultar/reconciliar operações, timeouts, retentativas e tratamento de sequência após falha terminal?
11. Retenção e escopo das chaves idempotentes, política de retry, limites de taxa/corpo e formato final dos erros.
12. No fluxo local de publicação, o Administrativo solicita e o Storefront decide. `blocked` e `awaiting_compliance` são resultados terminais que consomem a sequência; continuam pendentes o status HTTP/envelope exatos e quais operações serão processadas assincronamente, sem permitir bypass de conformidade.

Até essas questões serem resolvidas, os exemplos são material para revisão e não devem ser usados como payload definitivo de integração.
