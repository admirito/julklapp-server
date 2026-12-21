// Small helps for the phone pages. Every page also works without this file.
"use strict";

// The Kindle's live state on the overview.
const box = document.getElementById("status");
if (box) {
  const refresh = async () => {
    if (document.visibilityState === "visible") {
      try {
        const answer = await fetch("/setup/status");
        if (answer.status === 403) return location.reload();
        const now = await answer.json();
        box.className = "status " + now.state;
        box.querySelector("strong").textContent = now.headline;
        box.querySelector("span").textContent = now.detail;
      } catch {
        // No network for a moment; the next try may work.
      }
    }
    setTimeout(refresh, 3000);
  };
  setTimeout(refresh, 1500);
}

// One tap is enough: the button says that something happens, and cannot be tapped twice.
for (const form of document.querySelectorAll("form")) {
  form.addEventListener("submit", (event) => {
    const button = event.submitter;
    if (!button) return;
    if (button.dataset.confirm && !confirm(button.dataset.confirm)) {
      event.preventDefault();
      return;
    }
    setTimeout(() => {
      button.disabled = true;
      if (button.dataset.busy) button.textContent = button.dataset.busy;
    });
  });
}
// "Back" may show the page as it was left, with the button still disabled.
addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});

// How many characters are left for a message.
const text = document.querySelector("textarea[maxlength]");
const left = document.getElementById("left");
if (text && left) {
  const count = () => {
    left.textContent = left.dataset.text.replace("{n}", text.maxLength - text.value.length);
  };
  text.addEventListener("input", count);
  count();
}

// Share the message link with the phone's own share menu, or copy it.
const share = document.getElementById("share");
if (share) {
  share.hidden = false;
  share.addEventListener("click", async () => {
    const { link, text: words, copied } = share.dataset;
    if (navigator.share) {
      navigator.share({ text: words, url: link }).catch(() => {});
    } else if (navigator.clipboard) {
      await navigator.clipboard.writeText(`${words} ${link}`);
      share.textContent = copied;
    } else {
      getSelection().selectAllChildren(document.getElementById("link"));
    }
  });
}

// The contact address stands in the page backwards, where programs that collect addresses do not find
// it. A tap opens a mail, and shows the address as text, to copy it where no mail opens.
const mail = document.getElementById("mail");
if (mail) {
  mail.hidden = false;
  const write = () => {
    const address = [...atob(mail.dataset.address)].reverse().join("");
    document.querySelector("#address img")?.replaceWith(address);
    location.href = `mailto:${address}?subject=${encodeURIComponent(mail.dataset.subject)}`;
  };
  mail.addEventListener("click", write);
  document.querySelector("#address img").addEventListener("click", write);
}
