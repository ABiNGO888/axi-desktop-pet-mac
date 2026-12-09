from caption_animation import SentencePlayback,sentences,place_caption
assert sentences('你好！今天开心吗？再见',True)==['你好！','今天开心吗？','再见']
assert sentences('数值3.14。下一句。',True)==['数值3.14。','下一句。']
p=SentencePlayback();p.feed('阿蜥','delta','你好！今');p.feed('阿蜥','delta','天开心吗？');p.feed('阿蜥','done','你好！今天开心吗？再见');p.feed('阿蜥','done','你好！今天开心吗？再见')
assert p.sample(0)=='你好！' and p.sample(1)=='你好！' and p.sample(9)=='今天开心吗？' and p.sample(18)=='再见' and p.sample(27)==''
p.reset();p.feed('阿蜥','delta','Hello');p.feed('阿蜥','delta',' world');p.feed('阿蜥','done','');assert p.sample(0)=='Hello world'
p.reset();p.feed('你','partial','早上好');p.feed('阿蜥','partial','你好！');assert p.sample(0)=='早上好' and p.sample(9)=='你好！'
count=0
for sx in (-1920,0,1920):
 for x in range(sx,sx+1201,100):
  for y in range(0,451,50):
   pet=(x,y,231,350);screen=(sx,0,1440,800);r=place_caption(pet,screen,lambda mw:(min(290,mw),96))
   assert r is not None
   _,(a,b,w,h)=r;assert a>=sx and b>=0 and a+w<=sx+1440 and b+h<=800
   assert a+w<=x or a>=x+231 or b+h<=y or b>=y+350;count+=1
assert place_caption((0,0,1440,800),(0,0,1440,800),lambda mw:(mw,80)) is None
print(f'PASS: partial/delta/final sentence queue, deduplication, {count} non-overlap placements, no-space fallback')
