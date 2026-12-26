# Gerador de jogos da Mega-Sena

Versão em Python do gerador: API em FastAPI, tela em Streamlit e o mesmo login para os dois.

O gerador não aumenta a chance de acertar. Ele evita dezenas muito apostadas, para o prêmio tender a ser dividido com menos gente.

## Como está montado

```
app.py               entrada: Streamlit em / e a API em /api, no mesmo servidor
streamlit_app.py     telas (não calcula nada, só chama a API)
front/cliente.py     chamadas HTTP com token
front/visual.py      cores, cabeçalho e bolinhas
api/                 FastAPI: rotas, login, banco
nucleo/              regras, popularidade, geração, teste e modelo
  estatisticas.py    as 112 colunas do modelo, calculadas com os sorteios
  conferencia.py     como um jogo digitado teria ido no passado
  modelo.py          treino (scikit-learn), versões e opinião sobre os jogos
dados/sorteios.csv   concursos 1 a 3099 (15/12/2026)
dados/modelo.json    modelo original, com as notas do teste
dados/estudo.json    comparação dos algoritmos, mostrada na página O modelo
criar_acesso.py      cria ou troca o administrador principal
tests/               testes automáticos
```

## Telas

1. **Início:** o que o app faz e como usar.
2. **Sugerir divisão:** informe o orçamento, o concurso (Mega da Virada ou Mega-Sena comum) e quantos jogos aceita registrar. A ferramenta compara as divisões entre jogos de 6 a 10 dezenas e mostra a recomendada e as alternativas. Ao aprovar, gera e salva os jogos com os filtros salvos.
3. **Configurar jogos:** dezenas por jogo (6 a 10, dá para misturar), quantos jogos de cada, orçamento e cada filtro com botão de ligar. Fica salvo no banco, separado por usuário.
4. **Gerar jogos:** gera com a configuração salva.
5. **Minhas apostas**, com o botão **Ver a opinião do modelo**, e **Sorteios**.
6. **Conferir um jogo:** digite um jogo e veja como ele teria ido em todos os concursos, a opinião do modelo e em quais filtros não passa.
7. **Entenda o modelo:** para que serve, como ler as estimativas, como foi escolhido e o link do documento. Administradores treinam e trocam a versão aqui.
8. **Usuários** (só administradores): cria pessoas, desativa o acesso, gera nova senha e define outros administradores.

Trocar a própria senha e sair ficam no menu com o nome do usuário, no canto superior direito.

### Usuários

- O **administrador principal** é o `USUARIO` dos Secrets. A senha dele só muda com `python criar_acesso.py`, então ninguém fica trancado para fora.
- Quem é criado recebe uma senha temporária, mostrada uma única vez, e escolhe a própria no primeiro acesso.
- Cada pessoa vê só as próprias apostas e filtros; nem o administrador vê as dos outros. Os sorteios são os mesmos para todos, e só administradores atualizam.
- Quem tem apostas salvas não pode ser apagado, só desativado.
- Bancos da versão de login único são atualizados sozinhos na primeira abertura: o que já existia fica com o administrador principal.

### A opinião do modelo

- **Opinião:** se as dezenas do jogo forem sorteadas, o prêmio é dividido com menos gente que o normal? É uma regressão logística com 112 colunas.
- **Estimativas:** quantos ganhadores a combinação atrai por milhão apostado e quanto a quadra e a quina tendem a pagar. É uma regressão de Poisson.
- Não muda a chance de acertar e não estima a sena, que tem poucos ganhadores no histórico.

**Para manter atualizado:** ao enviar a planilha da Caixa em **Sorteios**, as 112 colunas se atualizam sozinhas. Para o modelo aprender com os concursos novos, um administrador clica em **Treinar nova versão** na página **Entenda o modelo**, compara as notas e escolhe **Usar**. Dá para voltar à anterior a qualquer momento.

**Documento completo:** publique o PDF e cole o link em **Entenda o modelo** > **Endereço do documento** (administrador). O botão aparece para todos.

### Agrupamentos do PHP

Filtro com a regra do gerador original: no máximo uma dezena de cada par, nas "linhas" (01-03, 02-04, 05-07...) e nas "colunas" (01-60, 02-59...). Vem ligado, também para quem já tinha configuração salva. É diferente de **Linhas e colunas do volante**.

### Como a sugestão é escolhida

- **Ganhar mais vezes:** maior chance de algum prêmio (quadra, quina ou sena).
- **Recuperar o gasto:** maior chance de ganhar pelo menos o valor apostado.
- **Equilíbrio (recomendada):** maior chance de recuperar o gasto entre as divisões que mantêm pelo menos 60% da maior chance de algum prêmio.

As chances vêm de simulação. Os prêmios são estimados: na Virada, os da última edição; no concurso comum, a mediana dos últimos 30. Os dois são corrigidos pela divisão de prêmios em vigor, que a planilha da Caixa revela. Quando a regra muda entre uma Virada e outra, o corte é registrado em `CORTES`, em `nucleo/sorteios.py`. Cada divisão usa no máximo dois tamanhos de jogo. A chance da sena só depende do valor apostado, então não entra na escolha.

Efeito de cada filtro no prêmio médio, sozinho, nos últimos 1.000 concursos (jogos de 7 dezenas, comparado com jogos ao acaso):

| Filtro | Quadra | Quina |
|---|---|---|
| Dezenas pouco apostadas | +21% | +32% |
| Dezenas até 31 | +4% | +6% |
| Soma | +1% | +2% |
| Os demais | até +1% | até +1% |

## Rodar no computador

Precisa de Python 3.12 ou mais novo.

```
python -m venv .venv
.venv\Scripts\activate          (Windows)   |   source .venv/bin/activate   (Linux/Mac)
pip install -r requirements.txt
streamlit run app.py
```

- Tela: http://localhost:8501
- Documentação da API: http://localhost:8501/api/docs (botão **Authorize**, mesmo usuário e senha)

O acesso inicial está em `ACESSO-INICIAL.txt`. Ele é o administrador principal; para trocar, rode `python criar_acesso.py`.

## Colocar no Streamlit Community Cloud

1. Suba a pasta para um repositório **privado** no GitHub. O `.gitignore` já deixa de fora `.streamlit/secrets.toml` e `ACESSO-INICIAL.txt`. Confira que eles não foram.
2. Em share.streamlit.io, crie o app apontando para o repositório, com **Main file path** = `app.py`.
3. Em **Advanced settings**, escolha Python 3.12 ou mais novo e cole em **Secrets** o conteúdo de `.streamlit/secrets.toml`.
4. Para não perder as apostas, crie um Postgres gratuito (Neon ou Supabase, por exemplo) e acrescente aos Secrets:

   ```
   DATABASE_URL = "postgresql://usuario:senha@servidor/banco?sslmode=require"
   ```

   **No Supabase, use o endereço do Session pooler** (botão **Connect** > **Session pooler**), algo como
   `postgresql://postgres.CODIGO:SENHA@aws-0-REGIAO.pooler.supabase.com:5432/postgres`.
   A conexão direta (`db.CODIGO.supabase.co`) exige IPv6 e não funciona no Streamlit Cloud.

   Para testar no computador antes de publicar: `python -m api.banco`.

   As tabelas são criadas sozinhas. **Sem isso, as apostas ficam em um arquivo que some quando o app reinicia.**

Se o app não abrir com `app.py`, troque o Main file path para `streamlit_app.py`. As telas são as mesmas; a API continua por trás, mas sem endereço próprio.

## API

| Método | Rota | O que faz |
|---|---|---|
| POST | `/auth/token` | Troca usuário e senha por um token de 8 horas |
| GET | `/conta` | Mostra quem está conectado |
| PUT | `/conta/senha` | Troca a própria senha |
| GET / POST | `/usuarios` | Lista ou cria pessoas (administrador) |
| PATCH / DELETE | `/usuarios/{id}` | Altera ou apaga (administrador) |
| POST | `/usuarios/{id}/senha` | Gera nova senha temporária (administrador) |
| GET / PUT / DELETE | `/configuracao` | Mostra, salva ou restaura a configuração |
| POST | `/configuracao/previa` | Diz quantos jogos passam nos filtros, sem gerar |
| POST | `/recomendacao` | Sugere como dividir um orçamento, sem gerar nem salvar |
| POST | `/apostas` | Gera os jogos e salva (sem `config`, usa a configuração salva) |
| GET | `/apostas` | Lista |
| GET | `/apostas/{id}` | Mostra uma aposta com os jogos |
| PATCH | `/apostas/{id}` | Muda nome, observação e "já registrada" |
| DELETE | `/apostas/{id}` | Apaga |
| GET | `/apostas/{id}/opiniao` | O que o modelo acha de cada jogo |
| POST | `/jogos/conferencia` | Confere um jogo digitado: histórico, filtros e opinião |
| PUT | `/modelo/documento` | Guarda o link do documento do modelo (administrador) |
| GET | `/modelo` | Modelo em uso, notas e comparação dos algoritmos |
| GET / POST | `/modelo/versoes` | Lista ou treina versões (administrador) |
| PUT | `/modelo/versoes/{id}` | Escolhe a versão em uso; 0 é a original (administrador) |
| GET / PUT | `/sorteios` | Mostra ou atualiza a base com a planilha da Caixa (atualizar: administrador) |
| POST | `/testes` | Compara o método com jogos ao acaso (só pela API) |
| GET | `/saude` | Diz se a API está no ar (única rota aberta, além do login) |

```python
import httpx

url = "http://localhost:8501/api"
token = httpx.post(f"{url}/auth/token", data={"username": "...", "password": "..."}).json()["access_token"]
r = httpx.post(f"{url}/apostas", headers={"Authorization": f"Bearer {token}"}, timeout=120,
               json={"nome": "Virada", "config": {"jogos_de_7": 14, "jogos_de_6": 98}})
print(r.json()["jogos"])
```

### API em outro servidor

Para outros sistemas usarem a API pela internet, hospede-a separada (Render, Railway, uma VM):

```
uvicorn api.main:api --host 0.0.0.0 --port 8000
```

Coloque nela `USUARIO`, `SENHA_HASH`, `CHAVE_TOKEN` e `DATABASE_URL` como variáveis de ambiente, e nos Secrets do Streamlit apenas `API_URL = "https://endereco-da-api"`.

## Segurança

- As senhas não são guardadas, só o hash (scrypt).
- Cinco erros de senha bloqueiam aquele usuário por um minuto.
- Trocar a senha ou desativar o acesso encerra as sessões abertas da pessoa.
- Recarregar a página pede o login de novo.

## Testes

```
pip install -r requirements-dev.txt
pytest
```
