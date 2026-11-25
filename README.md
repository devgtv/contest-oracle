<div align="center">

# 🔮 Contest Oracle

Discord bot que avisa quando vai ter contest no **Codeforces**, com **reaction roles** por divisão e lembretes antes do início.

</div>

## ✨ Funcionalidades

- **Notificação automática**: a cada minuto o bot verifica quais anúncios e lembretes estão pendentes e os publica no canal configurado, com horário no fuso local do usuário (`<t:...:F>`), contagem regressiva e duração.
- **Lembrete pré-contest**: envia um alerta automático antes do início do contest (padrão: `60` minutos, configurável via `REMINDER_MINUTES`, ou `0` para desativar).
- **Mudança de horário**: se o Codeforces reagendar um round já anunciado, o bot avisa com os horários antigo e novo. Se o round for adiado para fora da janela de lembrete, ele volta a receber um lembrete no novo horário.
- **Reaction roles por divisão**: membros reagem às reações para escolher de quais divisões querem receber alertas, e o bot cria os cargos automaticamente.
  - 🔵 `Div 1/2`
  - 🟢 `Div 3`
  - 🟡 `Div 4`
- **Consultas sob demanda**: `/listdivs` (com filtro opcional por divisão) e `/nextcontest` para conferir rapidamente os próximos contests.
  Os comandos e alertas compartilham a agenda por até cinco minutos. Um round deixa de aparecer assim que começa, mesmo que a agenda ainda esteja em cache.

## 🧩 Comandos

| Comando | Perfil | Descrição |
| --- | --- | --- |
| `/setchannel #canal` | Administrador | Define o canal onde os alertas serão enviados. |
| `/unsetchannel` | Administrador | Pausa os alertas do servidor sem apagar cargos ou histórico. Use `/setchannel` para retomar. |
| `/setreminder [minutes]` | Administrador | Ajusta a antecedência neste servidor (1 a 10.080 minutos). `0` desliga os lembretes; sem argumento, volta ao padrão `REMINDER_MINUTES`. |
| `/reactionrole` | Administrador | Cria/garante os cargos e publica a mensagem de reaction roles. |
| `/status` | Administrador | Mostra canal configurado, mensagem de reações, cargos, lembrete e histórico do servidor. |
| `/listdivs [division]` | Todos | Lista os próximos contests em embed, com filtro opcional por divisão. |
| `/nextcontest [division]` | Todos | Exibe apenas o próximo contest agendado (geral ou por divisão). |
| `/calendar [division]` | Todos | Baixa um `codeforces.ics` com os rounds com horário confirmado. Importe no Google Agenda, Apple Calendar ou Outlook. É uma cópia da agenda no momento da consulta. |

## 🚀 Como rodar

### 1. Crie o bot no Discord

1. Acesse o [Developer Portal](https://discord.com/developers/applications) e crie uma aplicação.
2. Em **Bot**, gere o token. Os *Privileged Gateway Intents* podem ficar desligados: o bot usa comandos slash e eventos de reação.
3. Em **OAuth2 → URL Generator**, marque `bot` + `applications.commands` e selecione estas permissões:
   - `View Channels`
   - `Send Messages`
   - `Embed Links`
   - `Attach Files` (para `/calendar`)
   - `Add Reactions`
   - `Read Message History`
   - `Manage Roles`
4. Use a URL para adicionar o bot e posicione o cargo dele **acima** dos cargos de divisão. Para que a menção também envie uma notificação, os cargos precisam ser mencionáveis ou o bot precisa de permissão de menção no canal de alertas.
   Os cargos de divisão devem ser exclusivos para inscrições, sem permissões de servidor. Se já existir um cargo com o mesmo nome e permissões adicionais, `/reactionrole` indicará qual precisa de ajuste.

### 2. Configure o ambiente

```bash
cp .env.example .env
# edite o .env e cole o token
```

Variáveis suportadas:

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `DISCORD_TOKEN` | *(obrigatória)* | Token do bot no Discord. |
| `REMINDER_MINUTES` | `60` | Minutos antes do contest para enviar lembrete (`0` desativa). |
| `DATA_DIR` | `.` | Pasta onde os arquivos `.json` de estado são salvos. |

### 3. Instale e rode

Requer **Python 3.10+**. O CI verifica as versões 3.10 a 3.15.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

O estado do bot (canais, contests anunciados, lembretes enviados e mensagens de reação) é persistido atomicamente em arquivos `.json` na pasta configurada em `DATA_DIR`.
Se um arquivo estiver corrompido, o bot interrompe a inicialização e indica o caminho. Restaure esse arquivo de um backup ou corrija o JSON antes de reiniciar; assim o histórico não é sobrescrito e alertas antigos não são reenviados por engano.

### Rodar em contêiner

A imagem executa o bot como usuário sem privilégios e salva o estado em `/data`. Para usar Docker com o `.env` acima:

```bash
docker build -t contest-oracle .
docker run -d --name contest-oracle --restart unless-stopped --env-file .env \
  -e DATA_DIR=/data -v contest-oracle-data:/data contest-oracle
```

Com **Docker Compose**, o mesmo volume é configurado automaticamente:

```bash
docker compose up -d --build
docker compose logs -f bot
```

Use apenas uma instância por token para evitar alertas duplicados. `docker compose down` preserva o volume; se migrar de uma instalação Python, copie os JSONs de `DATA_DIR` para o volume com o bot parado.

### Desenvolvimento

```bash
pip install -r requirements-dev.txt
ruff check .
ruff format --check .
pytest
```

## 🧠 Estrutura do projeto

- [`main.py`](main.py) — cliente Discord, comandos slash, loop de verificação e eventos de reação.
- [`codeforces.py`](codeforces.py) — cliente HTTP assíncrono da agenda do Codeforces. Uma falha da API é sinalizada nos comandos; não é exibida como agenda vazia.
- [`calendar_export.py`](calendar_export.py) — exportação iCalendar em UTC.
- [`contests.py`](contests.py) — módulo puro para classificação de divisões, filtragem de lembretes, ordenação e formatação.
- [`storage.py`](storage.py) — leitura e escrita atômica (UTF-8) dos arquivos JSON de estado.
- [`tests/`](tests/) — testes unitários para classificação, persistência e fluxos do bot.

## 📄 Licença

Distribuído sob a licença [MIT](LICENSE).
