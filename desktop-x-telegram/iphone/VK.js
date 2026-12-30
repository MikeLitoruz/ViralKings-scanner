// + VK for Scriptable. Run once in Scriptable to configure. No secrets in this file.
const key = "nl.videokings.vk-intake.v1";

async function configure() {
  const form = new Alert();
  form.title = "+ VK setup";
  form.message = "Use a dedicated bot and the private +VK START message link. Existing settings change only when you tap Save.";
  form.addSecureTextField("BotFather token");
  form.addTextField("https://t.me/c/.../...");
  form.addAction("Save");
  form.addCancelAction("Cancel");
  if (await form.presentAlert() !== 0) return "Cancelled";
  const token = form.textFieldValue(0).trim();
  const link = /^https:\/\/t\.me\/c\/([1-9]\d{0,14})\/[1-9]\d{0,9}$/.exec(form.textFieldValue(1).trim());
  if (!/^\d{5,16}:[\w-]{25,100}$/.test(token) || !link) return "Check the bot token and private message link.";
  Keychain.set(key, JSON.stringify({token, chat:"-100" + link[1]}));
  return "Saved in Keychain. Share one public X post to check delivery.";
}

async function submit(input) {
  const parts = Array.isArray(input) ? input : [input];
  const ids = new Set();
  for (const value of parts) {
    if (typeof value !== "string" || value.length > 20000) return "Share one X post link.";
    const links = value.match(/https?:\/\/[^\s<>"']+/gi) || [];
    for (const url of links) {
      const match = /^https:\/\/(?:(?:www|mobile|m)\.)?(?:x|twitter)\.com\/(?:[A-Za-z0-9_]{1,15}\/status(?:es)?|i\/web\/status)\/([1-9]\d{0,19})(?:\/(?:video|photo)\/\d+)?\/?(?:[?#].*)?$/i.exec(url);
      if (match) ids.add(match[1]);
    }
  }
  if (ids.size !== 1) return "Share one direct X post link. No message sent.";
  if (!Keychain.contains(key)) return "Run VK in Scriptable first.";
  const {token,chat} = JSON.parse(Keychain.get(key));
  const text = "+VK " + Array.from(ids)[0];
  const req = new Request("https://api.telegram.org/bot" + token + "/sendMessage");
  req.method = "POST";
  req.headers = {"Content-Type":"application/json"};
  req.body = JSON.stringify({chat_id:chat, text, disable_notification:true});
  req.timeoutInterval = 20;
  req.onRedirect = () => null;
  const reply = await req.loadJSON();
  if (reply.ok === true && reply.result?.chat?.type === "channel" &&
      String(reply.result.chat.id) === chat && reply.result.text === text) return "✓ + VK · Telegram received the post ID.";
  return "Not confirmed. Check the channel and bot permissions.";
}

async function main() {
  try {
    const input = args.shortcutParameter ?? (args.urls?.length ? args.urls : args.plainTexts);
    const setup = config.runsInApp && (input == null || input.length === 0);
    const result = setup ? await configure() : await submit(input);
    if (config.runsInApp || config.runsInActionExtension) {
      const alert = new Alert();
      alert.title = "+ VK";
      alert.message = result;
      alert.addAction("OK");
      await alert.presentAlert();
    }
    return result;
  } catch {
    return "Not confirmed. Check VK Intake before trying again.";
  }
}
Script.setShortcutOutput(await main());
Script.complete();
