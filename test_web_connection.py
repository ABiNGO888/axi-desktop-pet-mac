"""Optional real-network diagnostic. Run manually in the installed environment."""
import sys
from daily_lookup import fetch
from web_lookup import ddg,bing
from language_policy import preferred_locale
if __name__=='__main__':
    q=' '.join(sys.argv[1:]).strip() or '中央氣象署 Taiwan weather'
    print('Query:',q)
    ok=False
    for name,provider in [('DuckDuckGo HTML',ddg),('Bing RSS',bing)]:
        try:
            hits=provider(fetch,q,preferred_locale());print(name,':',len(hits),'results')
            for hit in hits[:2]:print(hit.title,hit.url)
            ok=ok or bool(hits)
        except Exception as exc:print(name,':',type(exc).__name__,str(exc))
    sys.exit(0 if ok else 1)
