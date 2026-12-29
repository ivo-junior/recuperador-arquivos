# Memória do projeto

- Projeto pessoal, separado de projetos de trabalho.
- Conversa e specs em português; commits em inglês (Conventional Commits).
- Pedido original: pesquisar um disco ou pasta, mostrar o que dá para recuperar e salvar em uma pasta destino.
- Visão ampliada (2026-12-28): suíte de recuperação, limpeza e segurança de arquivos, inspirada no CCleaner Professional Plus; a recuperação é o primeiro módulo. Decidido: **não** é um gerenciador tipo Explorer (sem navegar/copiar/mover/renomear). Ver `ROADMAP.md`.
- Apagamento seguro (módulo 6): sobrescreve o arquivo escolhido ao apagar, para não deixar nada recuperável. Não inclui limpar espaço livre do disco inteiro (fica fora de escopo por enquanto).
- Motivação: recuperar vídeos apagados em `Downloads`.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-ntfs"
phase: "SPECIFY"
status: "IN_PROGRESS"
last_update: "2026-12-28T00:00:00Z"
evidence_checksum: "NONE"
```
