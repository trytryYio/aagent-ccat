"""一次性完成「选图 → 发送 → 打开第 1 张候选卡」并在同一个 evaluate 里返回结果。

之前分多步调用时，扩展的 evaluate 与弹窗渲染存在竞态（经常拿不到 input）。
改成单个 atomic evaluate：内部用 sleep 串起来，避免跨请求竞态。
"""

import base64
import json
import os
import uuid

IMG = r"D:\Project\aagent-ccat\models\ui_test_shoe.jpg"
OUT = os.path.join(r"D:\Project\aagent-ccat\models", f"wb-ui1shot-{uuid.uuid4().hex[:8]}.json")

with open(IMG, "rb") as f:
    b64 = base64.b64encode(f.read()).decode()

code = """(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const log = [];
  const cam = Array.from(document.querySelectorAll('button')).find(b => b.innerHTML.includes('M6.827 6.175'));
  if (!cam) return JSON.stringify({err: 'no_camera', body: document.body.innerText.slice(0, 120)});
  cam.click();
  await sleep(500);
  const input = document.querySelector('input[type=file]');
  if (!input) return JSON.stringify({err: 'no_input_after_click', body: document.body.innerText.slice(0, 160)});
  const bin = atob("%(b64)s");
  const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  const dt = new DataTransfer();
  dt.items.add(new File([arr], 'ui_test_shoe.jpg', { type: 'image/jpeg' }));
  input.files = dt.files;
  input.dispatchEvent(new Event('change', { bubbles: true }));
  await sleep(900);
  log.push('picked: ' + (!document.querySelector('.dialog-backdrop')));

  const send = Array.from(document.querySelectorAll('button')).find(b => b.innerHTML.includes('M6 12'));
  if (!send) return JSON.stringify({err: 'no_send', log, body: document.body.innerText.slice(0, 160)});
  send.click();
  await sleep(9000);
  log.push('cards=' + document.querySelectorAll('.candidate-card').length);

  const card = document.querySelector('.candidate-card');
  if (!card) return JSON.stringify({err: 'no_card', log, body: document.body.innerText.replace(/\\n+/g,' | ').slice(0, 260)});
  card.click();
  await sleep(1500);
  const dlg = document.querySelector('.dialog-backdrop');
  const text = dlg ? dlg.innerText.replace(/\\n+/g, ' | ') : '';
  const imgs = dlg ? Array.from(dlg.querySelectorAll('img')).map(i => ({ w: i.naturalWidth, src: (i.currentSrc||i.src).slice(0, 60) })) : [];
  return JSON.stringify({
    log,
    dialogOpen: !!dlg,
    head: text.slice(0, 120),
    hasNoDetailHint: text.includes('暂无详情图片'),
    imgCount: imgs.length,
    imgsOk: imgs.filter(i => i.w > 0).length,
  });
})()""" % {"b64": b64}

with open(OUT, "w", encoding="utf-8") as f:
    json.dump({"action": "evaluate", "args": {"code": code}, "session": "ui-verify"}, f, ensure_ascii=False)
print(OUT)