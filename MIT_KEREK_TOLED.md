# Amit most tőled kérek

## Most, paper trade induláshoz

1. Töltsd le és bontsd ki a csomagot.
2. Nyisd meg PowerShellben a projekt mappát.
3. Futtasd:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
copy .env.example .env
py main.py --offline --reset-paper
py main.py
```

4. Küldd vissza nekem:
   - a teljes terminál kimenetet,
   - ha van hiba, az utolsó 30-50 sort,
   - a `logs/errors` fájl tartalmát, ha létrejött.

## Amit NE adj meg most

- Binance API key
- Binance secret key
- jelszó
- éles futures engedély

## Ami később kellhet éles micro teszthez

Csak akkor, ha a paper trade több futáson át rendben ment:

- külön Binance API kulcs,
- IP whitelist,
- minimum jogosultság,
- kis tőke,
- isolated futures ellenőrzés,
- külön élesítési checklist.

Most ez még nem kell.
