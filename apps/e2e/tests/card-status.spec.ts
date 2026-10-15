import { WOODWORKING, expect, feedItem, open, test } from "./fixtures";
import { actionStatus, cardButton } from "./cards";

const video = WOODWORKING.videos[0];
const MARKED = `Marked “${video.title}” as more like this.`;

test("a status goes after a while, with a button to undo it until then", async ({
  page,
}) => {
  await open(page, "/");
  await page.clock.install();
  await cardButton(feedItem(page, video.title), "More like this").click();
  await expect(actionStatus(page, MARKED)).toBeVisible();

  await page.clock.fastForward(5_000);
  await expect(actionStatus(page, MARKED)).toBeVisible();
  await page.clock.fastForward(6_000);

  await expect(actionStatus(page, MARKED)).toHaveCount(0);
  // The card keeps what was pressed.
  await expect(
    cardButton(feedItem(page, video.title), "More like this"),
  ).toHaveAttribute("aria-pressed", "true");
});

test("a status stays while the pointer is on it, or focus is in it", async ({
  page,
}) => {
  await open(page, "/");
  await page.clock.install();
  await cardButton(feedItem(page, video.title), "More like this").click();
  const status = actionStatus(page, MARKED);
  await expect(status).toBeVisible();

  // The pointer on its button holds it...
  await status.getByRole("button", { name: "Undo" }).hover();
  await page.clock.fastForward(30_000);
  await expect(status).toBeVisible();
  // ...and it goes a while after the pointer has left.
  await page.mouse.move(2, 2);
  await page.clock.fastForward(11_000);
  await expect(status).toHaveCount(0);

  // So does focus in it, on its Undo button.
  await cardButton(feedItem(page, video.title), "Less like this").click();
  const next = actionStatus(page, "Marked");
  await next.getByRole("button", { name: "Undo" }).focus();
  await page.clock.fastForward(30_000);
  await expect(next).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(actionStatus(page, "Undone.")).toBeVisible();
});
