# portal-do-naca-tts

Trabalhador que gera a narração em MP3 das notícias do Portal do Naça com o Kokoro TTS 82M (modelo quantizado) e a voz **Dora** (`pf_dora`). Roda no GitHub Actions, sem API paga.

Este repositório contém só código. Não guarda notícias, áudios, credenciais nem dados administrativos.

## Como funciona

1. Manualmente (agendamento desativado nesta versão inicial), o workflow consulta a fila do portal.
2. O portal entrega uma tarefa com os parágrafos da notícia e dois endereços de envio de validade curta.
3. O trabalhador normaliza siglas, placares, horas, datas e valores (`tts/texto.py`, `tts/pronuncias.json`), gera o áudio frase por frase e monta o MP3.
4. Envia o MP3 e um JSON com o início e o fim de cada frase direto ao armazenamento privado e avisa o portal.
5. O portal apaga o áudio anterior da mesma notícia. Se o texto mudar, uma nova tarefa nasce sozinha.

O áudio só entra em uso quando `ativo` está ligado no portal. Com `ativo = false`, a execução termina sem gerar nada.

## Instalação

1. Crie o repositório `portal-do-naca-tts` na sua conta do GitHub e envie estes arquivos.
2. Em **Settings → Secrets and variables → Actions → New repository secret**, crie:
   - `TTS_URL`: endereço da fila do portal (o administrador do portal informa).
   - `TTS_TOKEN`: credencial exclusiva do trabalhador (o administrador do portal informa).
3. Em **Actions**, habilite os workflows. Confira em **Settings → Billing** que a cobrança adicional está desativada (limite de gastos em zero).
4. Rode **Gerar áudio das notícias → Run workflow** uma vez para testar. O log deve mostrar "Geração desativada no portal" enquanto a ativação estiver desligada.

## Limites e custos

- Repositório público: minutos de Actions gratuitos. Repositório privado: os minutos incluídos dependem do plano da conta; confira antes de ativar.
- Cada execução processa no máximo `MAX_TAREFAS` (3) notícias e para após `TEMPO_MAX_SEG` (1500 s). Tempo medido: cerca de 0,45 s de processamento por segundo de áudio, pico de 417 MB de memória, em servidor de 4 CPUs.
- O modelo (92 MB, conferido por SHA-256) fica em cache entre execuções.
- O GitHub desativa agendamentos em repositórios sem atividade por 60 dias. Rode o workflow manualmente para reativar.

## Segurança

- O trabalhador usa só `TTS_URL` e `TTS_TOKEN`. O token só consegue pegar tarefas e devolver resultados; não lê nem altera mais nada. O portal guarda apenas o hash dele.
- Os logs mostram identificadores, contagens, tempos e o tipo do erro. Nunca o texto da notícia, endereços de envio nem o token. Mantenha assim ao alterar o código.
- Não coloque notícias, áudios, `.env` nem credenciais neste repositório.
- Para trocar o token: peça um novo ao administrador do portal e atualize o segredo `TTS_TOKEN`. O antigo deixa de funcionar.

## Tentativas e falhas

O portal controla a fila: no máximo 3 tentativas por tarefa, com espera entre elas. Uma tarefa travada volta sozinha após 25 minutos. Falhas definitivas aparecem no painel do portal, que também permite gerar de novo.

## Licenças

- Kokoro-82M, kokoro/ONNX Community: Apache-2.0.
- `onnxruntime`: MIT. `soundfile`: BSD-3 (usa a libsndfile, LGPL).
- `phonemizer-fork` e o espeak-ng: GPL-3.0 ou posterior. Rodam apenas neste trabalhador e não são distribuídos aos visitantes; o áudio gerado é a única saída. Confirme com seu assessor jurídico se pretende redistribuir este código.

## Desenvolvimento

```
pip install -r requirements.txt
python -m unittest discover -s tests -t .
```

O JSON de marcações tem `versao`, `voz`, `hash`, `duracao`, `sincronizacao: "frase"` e a lista `frases` com `paragrafo`, `inicio_char`, `fim_char`, `inicio`, `fim` (em segundos) e `texto`. Não há tempos por palavra.
