"""Análises prontas. Funcionam sem chave de API e servem de referência para a avaliação."""

PRESETS: dict[str, str] = {
    "Receita por canal": (
        "res = df.groupby('canal')['receita_brl'].sum().sort_values(ascending=False).round(2)\n"
        "print(res)\n"
        "res.plot(kind='bar', title='Receita por canal (R$)')\n"
        "plt.ylabel('R$'); plt.xlabel('Canal')"
    ),
    "Spread médio por canal": (
        "res = df.groupby('canal')['spread_pct'].mean().sort_values().round(3)\n"
        "print(res)\n"
        "res.plot(kind='barh', title='Spread médio por canal (%)')\n"
        "plt.xlabel('%')"
    ),
    "Volume mensal em USD": (
        "usd = df[df['moeda'] == 'USD']\n"
        "res = usd.groupby(usd['data'].dt.to_period('M'))['valor_moeda'].sum().round(2)\n"
        "print(res)\n"
        "res.plot(kind='line', marker='o', title='Volume mensal negociado em USD')\n"
        "plt.ylabel('USD'); plt.xlabel('Mês')"
    ),
    "Top 5 clientes por valor": (
        "res = df.groupby('cliente')['valor_brl'].sum().nlargest(5).round(2)\n"
        "print(res)"
    ),
    "Resumo geral": (
        "print('Operações:', len(df))\n"
        "print('Volume total em R$:', round(df['valor_brl'].sum(), 2))\n"
        "print('Receita total em R$:', round(df['receita_brl'].sum(), 2))\n"
        "print('Spread médio (%):', round(df['spread_pct'].mean(), 3))"
    ),
    "Operações atípicas (z-score do spread)": (
        "z = (df['spread_pct'] - df['spread_pct'].mean()) / df['spread_pct'].std()\n"
        "out = df.assign(z=z.round(2))[z.abs() > 3][['id', 'data', 'cliente', 'canal', 'spread_pct', 'z']]\n"
        "print(f'{len(out)} operações com |z| > 3 em {len(df)}')\n"
        "print(out.sort_values('z', ascending=False).head(10))"
    ),
    "Regressão: receita ~ volume": (
        "x = df['valor_brl'].to_numpy(); y = df['receita_brl'].to_numpy()\n"
        "slope, intercept = np.polyfit(x, y, 1)\n"
        "r2 = np.corrcoef(x, y)[0, 1] ** 2\n"
        "print(f'receita ≈ {slope:.5f} × valor + {intercept:.2f}   (R² = {r2:.3f})')\n"
        "plt.scatter(x, y, s=6, alpha=0.4); plt.plot(np.sort(x), slope * np.sort(x) + intercept, color='C3')\n"
        "plt.xlabel('Valor da operação (R$)'); plt.ylabel('Receita (R$)'); plt.title('Receita vs. volume')"
    ),
}
