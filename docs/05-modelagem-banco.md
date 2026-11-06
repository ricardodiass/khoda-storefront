# Modelagem do Banco de Dados — Khoda

## 1. Objetivo

Definir a estrutura relacional do PostgreSQL da Khoda Storefront,
mantendo integridade dos dados, rastreabilidade e separação entre
catálogo, fornecedores e operações comerciais.

## 2. Padrões técnicos

- PostgreSQL 16.
- SQLAlchemy 2.
- Alembic para migrações.
- UUID como identificador das entidades.
- NUMERIC para valores monetários.
- Datas com fuso horário.
- Restrições de integridade no banco.
- Índices para consultas frequentes.
- Relacionamentos com chaves estrangeiras.

## 3. Entidades iniciais

### User
Representa a identidade de autenticação dos clientes e operadores.
Armazena e-mail, hash da senha, situação da conta e datas de controle.
Nunca armazena senhas em texto puro.

### Role
Representa os perfis de autorização do sistema.

### UserRole
Associa usuários aos seus respectivos perfis de autorização.


### Brand
Representa as marcas dos produtos.

### Category
Organiza o catálogo em categorias e subcategorias,
com relacionamento hierárquico.

### Supplier
Armazena os dados cadastrais dos fornecedores e sua situação
de aprovação comercial.

### SupplierDocument
Armazena metadados e referências privadas dos documentos
de identificação e procedência dos fornecedores.

### Product
Representa os produtos disponíveis no catálogo.

### ProductSupplier
Relaciona produtos e fornecedores, permitindo múltiplas
origens para um mesmo produto.

### ComplianceReview
Registra cada avaliação de procedência e legitimidade
da comercialização de uma origem de produto.

### ComplianceEvidence
Armazena referências às evidências utilizadas em cada avaliação.

### ProductVariant
Representa as variações comerciais do produto,
incluindo SKU, numeração, sistema de tamanho, cor e preço.

### ProductImage
Armazena as referências das imagens, textos alternativos
e ordenação da galeria de cada produto.

## 4. Relacionamentos

- User possui vários UserRoles.
- Role possui vários UserRoles.
- User pode cadastrar vários SupplierDocuments.
- User pode realizar várias ComplianceReviews.

- Brand possui vários Products.
- Category possui vários Products.
- Category pode possuir uma Category pai.
- Product possui várias ProductVariants.
- Product possui várias ProductImages.
- Product relaciona-se com vários Suppliers por ProductSupplier.
- Supplier possui vários SupplierDocuments.
- ProductSupplier possui várias ComplianceReviews.
- ComplianceReview possui várias ComplianceEvidence.

## 5. Situações de negócio

### Fornecedores

- pending_review
- under_review
- approved
- suspended
- rejected

### Produtos

- draft
- under_review
- published
- archived

### Avaliações de procedência

- pending
- approved
- rejected
- expired

## 6. Regra de publicação

A publicação exige:

1. Produto cadastrado e válido.
2. Fornecedor aprovado.
3. Relação válida entre produto e fornecedor.
4. Avaliação de procedência e comercialização aprovada.
5. Evidências documentais suficientes e verificadas.
6. Aprovação ainda válida.

A regra será implementada nos serviços da aplicação
e protegida por testes automatizados.

## 7. Segurança documental

Documentos de fornecedores e evidências de procedência
serão armazenados em espaço privado.

O PostgreSQL armazenará metadados, hashes e referências
aos arquivos, sem disponibilizar URLs públicas dos documentos.

## 8. Produtos e variações

Cada variação terá SKU único.

Os tamanhos registrarão seu sistema de referência:
BR, US, EU ou UK.

Os valores monetários utilizarão precisão decimal
e a moeda será identificada explicitamente.

## 9. Auditoria

As avaliações e aprovações deverão registrar o responsável,
a data, a situação e as evidências utilizadas.

ComplianceReview terá referência ao User responsável pela decisão.
Uma avaliação pendente poderá não possuir responsável definido,
mas uma decisão final deverá identificar obrigatoriamente o avaliador.

A identidade dos responsáveis será vinculada ao módulo
de autenticação e usuários.

## 10. Expansão planejada

Após o catálogo e a conformidade, serão modelados:

- Clientes e endereços.
- Estoque e movimentações.
- Carrinhos.
- Pedidos.
- Pagamentos.
- Entregas.
- Notificações.

Nenhuma migração inicial definitiva será gerada
antes da conclusão da modelagem e dos relacionamentos.
