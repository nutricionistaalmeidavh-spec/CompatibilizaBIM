# Gabarito: quantos tubos saem certos

Mede a conversão contra uma resposta que não vem do próprio programa.

## Desenhos de resposta conhecida

```
python -m compatibilizabim_core.benchmark.cli conhecidos --output gabarito
```

Gera 13 DXFs, converte e mostra metros certos, perdidos e inventados, bitolas, conexões e redes. Cada desenho imita uma
dificuldade vista em planta (cruzamento, caixa, hachura, seta, legenda, linha dupla, dois pavimentos). O teste
`tests/test_answer_key_p1.py` exige acerto total em todos: ao achar um erro novo, desenhe o caso em
`benchmark/known_drawings.py` e só depois corrija o motor.

Acertar estes 13 não quer dizer acertar qualquer planta. Eles foram desenhados por quem escreveu o motor.

## Desenho real, conferido por uma pessoa

```
python -m compatibilizabim_core.benchmark.cli planilha --project X.cbim.json --report X.validation.json --output conferencia
python -m compatibilizabim_core.benchmark.cli contar --sheet conferencia/conferencia.csv --checked-by "Nome"
```

1. Abra o desenho original no CAD e insira `conferencia.dxf` no ponto 0,0. Cada tubo convertido tem um número.
2. Na planilha, escreva em `resposta`: `certo`, `inventado` ou `sistema errado`. Se a bitola estiver errada, ponha a certa em `bitola_certa_mm`.
3. Para cada tubo que o programa não criou, acrescente uma linha com `faltou` e o comprimento em metros.

Tubo sem resposta não entra na conta, e o resultado traz o nome de quem conferiu.
