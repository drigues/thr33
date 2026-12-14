# Spec: página de caso Óbidos — versão 1.1 (narração)

Data: 14 dez. 2026. Páginas: `/produtos/obidos/` e `/en/products/obidos/`.

## Objectivo

Apresentar a versão 1.1 do «Óbidos — Guia da Vila»: app para iPhone, Android e web, 23 pontos e cinco
personagens que contam 18 histórias com imagens «como era». A página deixa ouvir três narrações reais da
app, num leitor que simula o ecrã «Ouvir».

## Origem dos materiais (nada novo é gerado)

- Capturas e painel das lojas: Figma `obidos-app`, página «Marca e lojas», frames «Lojas v1.1 — App Store
  6,9″» PT (342:2) e EN (344:210). Ecrãs: mapa, cartão do ponto, lista dos 23 pontos e ficha.
- Narrações, legendas com tempos, retratos e reconstituições: repositório `obidos-app` (v1.1),
  `mobile/content/narracoes.json` e `mobile/assets/narracao/`. As reconstituições e os retratos são os do
  Figma da app (Pontos — imagens como era; Foundations › Personagens).
- Narrações escolhidas: N18 Castelo (D. Afonso Henriques), N07 Igreja de Santa Maria (Rainha D. Leonor) e
  N03 Padrão Camoniano (Livreiro). As fotos de hoje destas três são CC BY (sem share-alike).

## Regras

- RN-1 Cada imagem gerada com IA tem, junto a ela, a etiqueta visível «Reconstituição gerada com IA»
  (EN «AI-generated reconstruction»), o autor (Navego) e a licença (CC BY 4.0). AI Act, art. 50.º.
- RN-2 Cada narração tem, junto ao áudio, a nota visível de que a voz e a personagem são geradas com IA.
- RN-3 Cada foto de hoje tem o autor e a licença, com link para a página na Wikimedia Commons.
- RN-4 Áudio alojado no site (`/assets/audio/obidos/`), `preload="none"`, sem autoplay, MP3 até 1 MB.
- RN-5 Transcrição completa visível num `<details>`, frase a frase, com os tempos em `data-inicio`/`data-fim`.
- RN-6 Sem JS: o `<audio controls>` nativo, as imagens e a transcrição ficam visíveis. Com JS: leitor com
  imagem a mudar com a frase, legenda, barra de progresso, recuar/avançar 10 s e escolha da narração.
- RN-7 PT e EN com a mesma estrutura; cada língua com o seu áudio e as suas capturas.
- RN-8 Sem pedidos a terceiros; sem estilos nem scripts inline (CSP); só tokens no CSS.
- RN-9 Não afirmar que a v1.1 já está nas lojas: «a caminho da App Store e do Google Play».

## Cenários de verificação (tests/check_site.py)

1. As etiquetas da página são Desafio, Construção, Narração, Stack, Aprendizagens.
2. A secção de narração tem 3 `<audio>` com `src` local existente, `preload="none"`, sem `autoplay`, e cada
   MP3 tem no máximo 1 MB; o áudio da página EN acaba em `-en.mp3` e o da PT não.
3. Cada narração tem um `<details>` com uma `<li>` por frase, com `data-inicio` e `data-fim` crescentes.
4. Cada imagem IA tem a etiqueta de IA na legenda; cada narração tem a nota de IA.
5. Cada foto de hoje tem link para commons.wikimedia.org com `rel="noopener noreferrer"`.
6. A página não fala de 25 pontos; fala de 23 pontos.
7. Os controlos do leitor existem no HTML com `hidden` (só aparecem com JS) e são `<button>` com nome.
8. O site.js tem a função `narrationPlayer` sem `innerHTML`, e o JS continua dentro do orçamento gzip.
