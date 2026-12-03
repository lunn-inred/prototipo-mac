# Sincronização pelo Google Drive

[← Voltar ao README](../README.md)

## Uso

Após cada gravação local bem-sucedida, a API marca a sincronização como pendente.
Ela agrupa gravações feitas em até 5 segundos e envia as mudanças em segundo
plano. Enquanto estiver aberta, também consulta o índice do Drive a cada 20
segundos e recebe novas versões. Após o login, cria ou recebe o índice
compartilhado automaticamente na primeira sincronização. A página **Sincronização** mostra o estado e
mantém **Sincronizar dados** para uma tentativa manual. A mesma operação envia e
recebe cadastros, GPS, saltos, medidas térmicas e arquivos de análises
completas/parciais. Alterações ainda apenas na interface não são enviadas nem
descartadas.

A tarefa automática também mostra sua etapa na página. Enquanto estiver ativa,
o botão manual fica desabilitado e o erro da tentativa anterior fica oculto.
No desktop Windows, progresso e tipos/origem de falhas são gravados em
`%LOCALAPPDATA%\MAC Performance\logs\api.log`. Não são registrados tokens,
URLs autenticadas, valores de consultas ou conteúdo das análises.

O sinal pendente fica em `MAC_BACKUPS_DIR/auto-sync-state.json` e sobrevive ao
reinício da API. Falhas mantêm o sinal e são tentadas novamente com espera
crescente até cinco minutos. `MAC_AUTO_SYNC_ENABLED=0` desativa o trabalhador;
o botão manual continua disponível. O Drive não precisa de webhook ou domínio
público para esta consulta periódica. A atualização entre computadores depende
da rede, do tamanho dos arquivos e da execução das duas APIs; não há garantia de
tempo real. Ao abrir ou interagir com outra página, consultas em cache podem
demorar até 10 segundos para refletir os dados recebidos.

No Windows instalado, o staging da sincronização fica em
`MAC_BACKUPS_DIR/.mac-sync-<uuid>`, nunca na raiz protegida de ProgramData.
A pasta é criada diretamente, sem retries de `tempfile.mkdtemp` que podem
mascarar uma negação de ACL no Windows. Falta de permissão é reportada antes
de acessar Drive/banco, sem ampliar as permissões da instalação.

Use a mesma pasta e a mesma conta Google autorizada em todas as instalações.
Mantenha `MAC_GOOGLE_BACKUP_FOLDER_ID` no `.env`: o nome da variável foi preservado
para compatibilidade. Cada computador mantém sua própria autorização OAuth.
Não compartilhe tokens, sessões nem `data/credentials/`.

Na primeira sincronização, a pasta existente será renomeada pelo ID para
**Analises MAC**. Não será criada outra pasta nem serão removidos os backups
antigos. O login continua apenas validando o acesso; após ele, a rotina automática
pode renomear a pasta e enviar o primeiro índice. Pode ser necessário autorizar novamente a pasta se o
Google não permitir renomeá-la. O ID permanece o mesmo.

## Formato no Drive

O EVA regional integra os dados do banco e os metadados dos ZIPs completos ou
parciais. As migrações `20261115_thermography_regional_zones.sql` e
`20261116_thermography_regional_eva.sql` devem ser aplicadas em todos os
computadores. Um índice publicado com as views anteriores é recusado pela
sincronização normal. A transição explícita desta instalação exige que o índice
do Drive ainda seja exatamente o último estado comum e que a mudança local de
estrutura corresponda às duas migrações. Não há DDL via sincronização.

```text
Analises MAC/
  analise-<uuid>-<hash>.zip
  analise-draft-<uuid>-<hash>.zip
  mac-sync-<uuid>.json
  ... índices e versões anteriores, além de backups legados existentes
```

Cada ZIP contém uma única análise, com originais, máscaras, temperaturas e
metadados, ou um estado parcial salvo. O índice JSON fica **fora dos ZIPs** e
contém os registros do banco, o contrato/versionamento de estrutura e as
referências dos ZIPs (ID Drive, revisão, hash do conteúdo e SHA-256 do pacote).
Assim, não é necessário baixar um ZIP para descobrir se a análise mudou.
ZIPs iguais são reaproveitados; uma alteração produz um novo objeto imutável.
O índice atual é publicado somente depois de enviar os arquivos necessários.

O banco é representado logicamente por tabela/chave primária, com valores
textuais PostgreSQL para preservar tipos e precisão. Todos os dados das tabelas
`public` são incluídos, inclusive usuários se presentes nesse schema. Não inclui
`.env`, autorizações Google, sessões externas nem outros schemas PostgreSQL.
O índice contém dados privados: não publique seus arquivos nem compartilhe a
pasta fora da equipe. Os hashes detectam corrupção, não autenticam o autor.

Os índices anteriores formam um histórico por referência ao índice pai. Arquivos
parciais de envios sem índice publicado não entram no estado compartilhado.
Não há limpeza automática: versões anteriores e ZIPs órfãos podem ocupar espaço.
Não apague índices/arquivos manualmente; eles podem ser necessários ao histórico.

## Mesclagem e conflitos

Cada instalação mantém em `MAC_BACKUPS_DIR/sync-state.json` o último estado
comum confirmado. Esse arquivo é privado e **não deve ser copiado para outro
computador**, assim como `installation.txt`. A cada operação são comparados:
estado comum, estado local e índice atual do Drive.

| Situação | Resultado |
|---|---|
| Alteração somente no local | Envia a alteração |
| Alteração somente no Drive | Recebe a alteração |
| Alterações em registros diferentes | Mescla ambas |
| Mesma alteração nos dois lados | Mantém uma versão |
| Exclusão de registro já sincronizado e outro lado inalterado | Propaga a exclusão |
| Registro novo, ainda não sincronizado | Preserva e compartilha |
| Alterações diferentes no mesmo registro, fora da coleta térmica duplicada | Recusa para revisão |
| Exclusão de um lado e edição do outro | Recusa para revisão |
| Análises locais e do Drive para o mesmo jogador/data | Mantém os arquivos e medidas térmicas da análise salva por último; em empate de horário, usa a do Drive |

Se um lado já tiver várias análises para a mesma coleta, a mesma seleção reduz
o conjunto a uma única versão antes de preparar os arquivos. O horário de
salvamento (`created_at`) da análise define a prioridade, não a
data da coleta. Os relógios dos computadores precisam estar corretos. Se duas
versões diferentes tiverem o mesmo horário, a do Drive prevalece automaticamente.
A versão local substituída fica na cópia preventiva; versões anteriores do Drive
permanecem no histórico de objetos imutáveis. Outros conflitos nos registros do
banco ainda bloqueiam a operação. A comparação de SQL é por registro completo,
não por coluna. A escolha por horário vale apenas para os arquivos e medidas
térmicas da coleta duplicada; GPS e saltos seguem a mesclagem normal.

Para as coletas térmicas resolvidas pela regra acima, IDs de `medida_valor` que
colidam com outras medidas são substituídos por IDs livres na mesclagem, sem
alterar atleta, medida, data ou valor. A base da comparação é normalizada junto
com os dois lados, evitando conflitos artificiais após a substituição. Essa
exceção exige que nenhuma chave estrangeira referencie `medida_valor`.

As tabelas precisam ter chave primária. **Fora dessa resolução térmica, não há
remapeamento automático de IDs numéricos**: duas instalações que criarem registros diferentes com a mesma chave
terão conflito, sem associação silenciosa a outro atleta. Prefira inicializar a
equipe com a mesma base e sincronizar antes/depois de cadastrar/importar dados.
Isso reduz, mas não elimina colisões offline. Identidades globais com UUID e
resolução interativa são evoluções futuras; esta versão para na detecção.

O índice é reconferido antes e depois da publicação. Se duas máquinas publicarem
sobre o mesmo pai ao mesmo tempo, inclusive pela rotina automática,
o histórico terá dois destinos e a sincronização será bloqueada para revisão.
O Drive não é um banco transacional; não há trava distribuída nem resolução
automática dessas ramificações. Preserve as duas cópias e peça revisão técnica,
em vez de apagar o índice ou escolher o arquivo de data mais recente.

## Estrutura do banco e migrações

O índice inclui a estrutura e sua identificação SHA-256: tabelas, colunas,
chaves, views, funções, triggers, índices, sequências e demais contratos já
inspecionados pelo mecanismo de backup. A estrutura local deve coincidir com
a compartilhada e com a base de sincronização da instalação.

Uma diferença bloqueia a operação **antes de publicar dados ou aplicar mudanças
locais**. A sincronização não executa SQL recebido do Drive e não instala DDL.
O erro informa as categorias de contratos divergentes (por exemplo, views,
tabelas/colunas ou chaves primárias), sem mostrar SQL ou registros dos atletas.
Essa indicação ajuda a diagnosticar instalações do Setup; não comprova sozinha
qual migração está ausente. Preserve o índice compartilhado e a base local.
Migrações são arquivos versionados distribuídos pelo aplicativo em
`backend/migrations/`; sua aplicação continua explícita, conforme o guia dessa
pasta. Atualizar apenas a view em uma máquina não atualiza as demais.

Esta migração de termografia tem um caminho de publicação explícito, descrito
em [Migrações](../backend/migrations/README.md). Ele publica uma nova revisão
com o esquema local migrado, preservando o histórico do Drive. Não é executado
pela rotina automática. Finalize as sincronizações pendentes e coordene todos
os computadores antes da mudança. Um segundo computador ainda com o estado
comum antigo não pode adotar automaticamente o novo índice: requer revisão da
base e atualização coordenada. Não apague `sync-state.json` para contornar
incompatibilidade, pois isso perde o histórico necessário às exclusões/conflitos.
Os limites de estrutura suportada são os mesmos do [backup lógico](backups.md).

A partir do release 1.0.6, um índice anterior à migração
`20261118_thermography_baseline.sql` pode receber a estrutura com
`termografia_basal` durante a sincronização normal. Isso exige que a diferença
seja exclusivamente a tabela e seus contratos exatos, com o restante da
estrutura, hash e chaves válidos. A tabela já precisa existir no banco local.
O índice antigo é representado em memória com uma tabela basal vazia; os demais
registros e o último estado comum são preservados para a mesclagem. Preferências
basais locais continuam participando da sincronização. Não há DDL remoto nem
remoção dos índices anteriores. Uma regressão do Drive para o contrato antigo
após a instalação já ter uma base com basal é recusada. Todos os computadores
devem ser atualizados para ler o novo contrato; outras divergências continuam
bloqueando a operação.

Quando local e Drive já possuem exatamente o mesmo schema com as duas novas
views térmicas, uma instalação com base anterior a essas migrações pode atualizar
automaticamente apenas os metadados dessa base durante a comparação. Os registros
e o histórico comum são preservados para detectar conflitos. Isso não aplica DDL,
não aceita outras mudanças de schema e só persiste a base após sincronizar com sucesso.
As 64 medidas regionais criadas por essas migrações são correlacionadas pelo nome
exato e grupo termografia quando os dois catálogos estão completos. IDs diferentes
são alinhados na comparação, incluindo os vínculos de `medida_valor`; os valores
não são alterados. Definições divergentes, colisões com outras medidas e referências
externas não suportadas bloqueiam a operação. Essa regra não se aplica a atletas,
GPS, saltos ou medidas fora do catálogo regional conhecido.

Cada instalação preserva seus IDs regionais locais; o índice compartilhado
preserva os IDs do catálogo já publicado. Receber esses mesmos dados em outro
computador não publica uma revisão só pela diferença dos IDs. Contadores de
sequência equivalentes também são comparados pelo próximo ID efetivo.

## Segurança e recuperação

- Exige banco local, login Google e chave da API. Nunca usa Supabase como fallback.
- A aplicação temporariamente bloqueia as rotas de dados durante a operação.
  Use uma única API por banco/diretório e não execute scripts de escrita externos.
  O bloqueio também ocorre na sincronização automática; salvamentos feitos
  nesse intervalo devem ser repetidos após a operação concluir.
  Prévia, segmentação e edição térmica que processam somente imagens/matrizes
  enviadas na requisição continuam disponíveis, com autenticação, pois não
  consultam nem gravam dados persistidos. Abrir/fechar o editor não marca uma
  gravação pendente de sincronização.
- SQL é aplicado com INSERT/UPDATE/DELETE dos registros alterados, **sem TRUNCATE**,
  respeitando vínculos e reajustando sequências para não reutilizar IDs antigos.
- Antes de alterar o SQL local, gera um ZIP preventivo completo em
  `MAC_BACKUPS_DIR/recovery-sync-<uuid>.zip`, sem enviá-lo ao Drive.
- Uma falha anterior ao commit reverte o SQL e compensa a publicação de arquivos.
  A publicação mantém a raiz de `MAC_ANALYSES_DIR` no lugar e prepara/move seus
  filhos dentro do próprio volume, compatível com bind mounts Docker e sem
  renomes entre filesystems. O diário também registra `.mac-incoming-*`.
  Se o índice já foi publicado, ele pode permanecer válido no Drive; uma nova
  tentativa mescla a partir da base anterior. Não promete atomicidade distribuída.
- Quedas abruptas ou falha durante/depois do commit deixam
  `restore-pending.json`: o acesso fica bloqueado até revisão técnica. Preserve
  esse diário, a cópia preventiva e as pastas `.mac-before-*`/`.mac-sync-*`.
- Falhas informam a etapa e a categoria (rede, PostgreSQL ou arquivos). O log do
  backend registra o ID da tarefa, o tipo da exceção e funções/linhas de origem,
  sem mensagens brutas, SQL, URLs autenticadas ou dados pessoais da exceção.
- Após sucesso, os caches desta interface são invalidados; análises não salvas
  permanecem preenchidas. Outros clientes abertos devem atualizar suas telas.
- Reserve espaço para cópia preventiva, ZIPs temporários e uma árvore de análises
  preparada. A operação baixa somente ZIPs necessários, mas o índice do banco é
  transferido completo. Limite do índice recebido: 128 MiB; ZIPs usam os limites
  já configurados de backup/extração. Não há streaming de alterações SQL.

Backups antigos continuam disponíveis pelos endpoints legados para recuperação
explícita, mas não são usados automaticamente como fonte de sincronização.
Restaurar um backup depois de iniciar a sincronização exige revisar o estado
comum: não trate uma recuperação de desastre como simples troca de computador.
