# Piloto offline de matching do AI Job Radar

**Decisão:** manter o baseline até que um teste cego mostre que uma alternativa organiza melhor os alertas. O score é uma heurística de priorização, não uma previsão de aprovação em ATS. Este kit é separado do repositório, não muda a produção, não coleta vagas, não envia alertas e não usa currículos pessoais.

## Rodar a demonstração

Requisitos: Git, Python 3.12 e uma cópia local do repositório que contenha o commit `8851553bddf99fffea70f6c1428bdd863347972e`. Por padrão, o script usa o repositório que contém esta pasta. Use `--repo CAMINHO` se a cópia estiver em outro local. Não instale dependências: o avaliador lê somente as definições de matching e suas constantes no snapshot Git verificado pelo identificador do commit. Ele não importa o monitor inteiro nem carrega o perfil de execução.

```bash
cd avaliacao-job-radar  # from the repository root
python3.12 -B avaliar.py --jobs vagas_demo.csv --labels rotulos_demo.csv --split ajuste
python3.12 -B -m unittest -v
```

A demonstração é inteiramente fictícia, inclusive os rótulos. Serve para testar o fluxo, não para decidir se a fórmula é melhor. `gates: null` significa que não há observações suficientes para aplicar o critério (menos de 10 vagas elegíveis ou sem rótulo 2 para algum perfil, ou sem alertas em um dos métodos).

## Preparar dados para o piloto

1. Copie os modelos CSV para `vagas.csv` e `rotulos.csv`. Use UTF-8 e vírgulas. Preserve as quebras de linha em `description`, usando aspas no CSV para a célula inteira. Não use dados de perfis reais. Use apenas anúncios públicos ou licenciados cuja utilização seja permitida.
2. Registre ~30 anúncios para `ajuste` e ~60 para `cego`. `job_id` deve ser único; `company_group` agrupa a mesma empresa mesmo quando a grafia ou a fonte mudar. Use `language` = `en`, `pt` ou `es`. Inclua todas as três línguas e diversas fontes nos dois grupos, e prefira datas mais recentes no conjunto cego. Remova duplicatas aproximadas manualmente; o script rejeita conteúdo idêntico após normalizar caixa/espaços, mas não consegue confirmar que duas grafias representam a mesma empresa.
3. Congele os três perfis fictícios em `perfis.json`. `experience` usa anos inteiros; `0` significa skill citada sem duração. `referrals` pode mapear empresas fictícias a contagens; mantenha o mesmo mapa para ambas as variantes.
4. Determine a elegibilidade de cada par perfil–vaga aplicando os mesmos filtros obrigatórios antes da comparação (título, região, regime remoto, salário, turno e janela de idade, conforme aplicável). Registre o critério em `reason`. O avaliador usa **esse conjunto congelado**, não reaplica filtros de coleta ou entrega. Para pares fora do conjunto, preencha `eligible=0` e deixe `relevance` vazio. Para pares elegíveis, preencha `eligible=1` e rotule **2** (vale alerta imediato), **1** (vale resumo semanal) ou **0** (irrelevante). Forneça uma justificativa curta para cada par, sem olhar os scores. Se houver dois avaliadores, registrem rótulos independentes antes de resolver divergências.
5. Mantenha os rótulos cegos separados durante o ajuste. Repita o comando acima com seus próprios arquivos, primeiro com `--split ajuste`. Só avalie `--split cego` depois de congelar a variante e os critérios. Guarde os arquivos e o JSON de cada rodada localmente para reprodução.

## Métricas e decisão

- O baseline usa o código congelado. A variante A muda **apenas** o multiplicador lexical de `1.8` para `1.0`, mantendo o teto. As duas variantes usam fit arredondado, referrals apenas como desempate e `job_id` como último desempate determinístico.
- `ndcg10` usa ganho `2^rótulo − 1`. É indefinido se não houver relevância positiva. `precision5` e `precision10` usam denominador fixo de 5 e 10, respectivamente; só o rótulo 2 conta como acerto. O ranking inclui todas as vagas elegíveis, sem corte de fit.
- `threshold` usa o corte padrão real de 40%. `matched_volume` usa, em cada perfil, a mesma quantidade de alertas emitidos pelo baseline a 40%, escolhendo o topo da lista de cada variante. Ambos mostram volume, irrelevantes (rótulo 0) e relevantes recuperados (rótulo 2). A taxa de irrelevantes é `null` quando não há alertas; o resumo usa taxa sobre todos os alertas e média simples das métricas de ranking por perfil.
- No cego, só considere a troca se A ganhar pelo menos **+0,03 em nDCG@10**, sem perder Precision@5, sem aumentar a taxa de alertas irrelevantes a 40% e sem recuperar menos rótulos 2 com volume igual. Mesmo que todos os gates passem, confira cada perfil; se o ganho se concentrar em poucos anúncios, amplie o piloto antes de mudar a produção. Não use um resultado de `ajuste` como confirmação.

### Controles e próximas rodadas

O controle com `Senior Support Engineer` e `Strong customer empathy and workflow documentation` reproduz lexical `0,5095` e fit **39,8%** para o currículo sintético específico usado na revisão (*Senior Support Engineer troubleshooting customer workflows*). O perfil `suporte_sre` do piloto usa outro texto deliberadamente. Para Python e SQL, ambos atendidos, o componente de requisitos é **47,5%**; lexical *fixado* em `0,40` gera **45,2%** no código Python. Com o corte binário, 4 anos de Kubernetes para um mínimo de 5, duração não informada e skill ausente recebem zero no componente de requisitos.

Piso, fallback, crédito parcial e IDF histórico são rodadas futuras, não opções deste avaliador. Se testar IDF, congele um corpus anterior ao cego. Separe estabilidade entre execuções com o mesmo estado de mudanças por atualização do corpus. Não descreva percentis do radar como percentis do mercado.
