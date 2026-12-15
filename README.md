# FDH Bet

Odds dos playoffs e do toilet bowl da liga Fantasy do Henry (Sleeper). Brincadeira entre amigos:
nada é apostado no site. A pessoa monta o bilhete, manda no WhatsApp e a aposta só vale depois de
confirmada e gravada em `data/bets.json`.

## Peças

| Arquivo | O que faz |
| --- | --- |
| `config.json` | Margem, desvio, simulações, limites, ajuste por exposição, número do WhatsApp |
| `fdh/price.py` | Busca Sleeper + ESPN (horários), simula as chaves, grava `data/odds.json` |
| `fdh/model.py` | Lógica pura: chaves, preços, limites, múltiplas, código do bilhete, liquidação |
| `fdh/bets.py` | Confere, confirma e liquida apostas em `data/bets.json` |
| `index.html`, `app.js`, `style.css` | Site estático que lê os dois JSON |
| `.github/workflows/odds.yml` | A cada 30 min (e quando `bets.json` muda): testa, reprecifica, publica no GitHub Pages |

## Comandos

```
python -m fdh.price --print          # recalcula e mostra as odds
python -m fdh.bets check CODIGO      # confere um bilhete contra as odds atuais, sem gravar
python -m fdh.bets confirm CODIGO [--odds atual|bilhete] [--apelido NOME]
python -m fdh.bets mk --tipo S --valor 20 --apelido NOME champ:7     # gera código a partir de uma descrição
python -m fdh.bets settle            # liquida o que já tem resultado
python -m fdh.bets placar
python -m unittest discover -s tests
```

## Modelo

- Semana atual: pontos esperados = 50% da projeção + 50% da média da temporada (`projection_weight`).
  A projeção é a soma das projeções do Sleeper da melhor escalação possível do elenco, com o scoring
  da liga; Out/IR/Doubtful ou bye conta zero. `projection_overrides` fixa a projeção de um jogador à mão.
- Semanas seguintes: média do time na temporada, puxada 3 semanas para a média da liga.
- Placar ~ Normal(esperado, 22). 200 mil simulações com semente fixa das duas chaves.
- Odd = 1 / (probabilidade x 1,08), arredondada para baixo.
- Exposição: a cada R$ 100 líquidos numa seleção, a probabilidade implícita anda 2 pontos (teto de 10);
  a margem do mercado nunca fica abaixo de 8%. Em pernas de múltipla conta valor x odd da perna.
- Um mercado de jogo fecha no primeiro kickoff da NFL com titular de um dos dois times. Maior/menor
  placar, especiais e longo prazo fecham no primeiro kickoff da semana e reabrem quando a rodada termina.
- Seeds: classificação oficial do Sleeper (vitórias, depois pontos), congelada quando os playoffs começam.

## Regras de `bets.json`

Única fonte de verdade. Nunca se apaga uma entrada; só o status muda
(`confirmada` → `ganhou` | `perdeu` | `anulada` | `cancelada`).

## Aposta direto pelo site (Vercel)

Com `api_url` preenchido no `config.json`, o bilhete não passa mais pelo WhatsApp: o site manda o código
e o PIN para `vercel/api/bet.js`, que valida (PIN, limite, mercado aberto, odd igual à atual) e grava em
`data/bets.json` com um commit pela API do GitHub. O commit dispara a Action, que reprecifica e publica.

- Projeto na Vercel com **Root Directory = `vercel`**.
- Variáveis de ambiente: `GH_TOKEN` (token fine-grained, Contents: Read and write, só neste repositório),
  `GH_REPO` (`henrihara18/fdh-bet`), `PINS` (JSON `{"pin": "apelido"}`), `ALLOW_ORIGIN` (`https://henrihara18.github.io`).
- Se a odd mudou, o bilhete é recusado e o site mostra a odd nova. Enquanto a Action não reprecifica
  depois de uma aposta (cerca de 1 minuto), novas apostas são recusadas com aviso para tentar de novo.
- Com `api_url` vazio, o site volta ao bilhete por WhatsApp.
- Testes: `node --test vercel/test/bet.test.js`.
