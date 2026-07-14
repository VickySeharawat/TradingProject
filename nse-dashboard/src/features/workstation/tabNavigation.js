export function handleTabListKeyDown(event, items, active, onChange) {
  const key = event.key;
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(key)) return;
  event.preventDefault();
  const currentIndex = Math.max(0, items.indexOf(active));
  let nextIndex = currentIndex;
  if (key === "ArrowLeft") nextIndex = (currentIndex - 1 + items.length) % items.length;
  if (key === "ArrowRight") nextIndex = (currentIndex + 1) % items.length;
  if (key === "Home") nextIndex = 0;
  if (key === "End") nextIndex = items.length - 1;
  const next = items[nextIndex];
  const tabList = event.currentTarget;
  onChange(next);
  requestAnimationFrame(() => {
    const tabs = [...tabList.querySelectorAll('[role="tab"]')];
    tabs[nextIndex]?.focus();
  });
}
