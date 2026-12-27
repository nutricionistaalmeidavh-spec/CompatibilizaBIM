# Instalar o CompatibilizaBIM Studio

Precisa de Windows 10 ou 11 de 64 bits e de 2 GB livres. Não precisa de internet, de Python nem do AutoCAD.

1. Abra o arquivo `CompatibilizaBIM-Studio-P1-Setup-….exe`.
2. Se o Windows mostrar "O Windows protegeu o computador", clique em **Mais informações** e depois em **Executar assim mesmo**. Isso aparece porque o instalador ainda não tem assinatura digital.
3. Escolha **Somente para mim**, confirme a pasta e clique em **Instalar**.
4. Deixe marcado **Executar CompatibilizaBIM Studio** e clique em **Concluir**.

Seus dados ficam em `Documentos\Engenharia360`. Desinstalar o programa não apaga essa pasta.

## Para conferir se está tudo certo

1. Abra **BIM** e crie um estudo.
2. Em **Converter CAD**, escolha um DWG pequeno.
3. Confira a medida, as camadas e os pavimentos, e converta.

## Trocar o IfcOpenShell

O IfcOpenShell e o IfcTester são LGPL. Eles ficam em `resources\runtime\_internal\ifcopenshell` e `ifctester`, dentro da pasta do programa. Dá para trocar essas pastas por outra versão compatível. As licenças de tudo o que vai no instalador estão em **Licenças de terceiros**, no menu da esquerda.
