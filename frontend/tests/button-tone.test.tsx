import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Example from "../app/example/page";
import { ButtonTone } from "../components/ButtonTone";
import { Navigation } from "../components/Navigation";
import { sample } from "./sample";

const key = "youju:button-tone";
const color = (name: string) => screen.getByRole<HTMLInputElement>("radio", { name });
const mobile = () => screen.getByRole<HTMLSelectElement>("combobox", { name: "主按钮配色" });

beforeEach(() => {
  localStorage.removeItem(key);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.removeItem(key);
  window.dispatchEvent(new StorageEvent("storage", { key }));
});

it("第一次打开和异常偏好均默认深墨黑，切换前不写偏好", () => {
  const first = render(<ButtonTone />);
  expect(color("深墨黑").checked).toBe(true);
  expect(localStorage.getItem(key)).toBeNull();
  first.unmount();
  localStorage.setItem(key, "invalid");
  render(<ButtonTone />);
  expect(color("深墨黑").checked).toBe(true);
  expect(mobile().value).toBe("ink");
  expect(localStorage.getItem(key)).toBe("invalid");
});

it("桌面和窄屏共用配色，重开后保留，返回深墨黑也能记住", () => {
  const first = render(<ButtonTone />);
  fireEvent.click(color("哑光陶棕"));
  expect(mobile().value).toBe("clay");
  expect(localStorage.getItem(key)).toBe("clay");
  first.unmount();
  render(<ButtonTone />);
  expect(color("哑光陶棕").checked).toBe(true);
  fireEvent.change(mobile(), { target: { value: "ink" } });
  expect(color("深墨黑").checked).toBe(true);
  expect(localStorage.getItem(key)).toBe("ink");
});

it("换色不触发工作区操作，查看只读示例时沿用同一选择", () => {
  const call = vi.fn();
  vi.stubGlobal("fetch", call);
  const last = localStorage.getItem("youju:last");
  const w = sample();
  const before = JSON.stringify(w);
  const first = render(
    <Navigation
      w={w}
      view="review"
      go={call}
      busy={false}
      analyzing={false}
      restart={call}
      refresh={call}
      exportFiles={call}
      help={call}
    />,
  );
  const header = screen.getByRole("banner");
  expect(within(header).queryByRole("radiogroup", { name: "主按钮配色" })).toBeNull();
  expect(within(header).queryByRole("combobox", { name: "主按钮配色" })).toBeNull();
  expect(header.getAttribute("data-tone")).toBe("ink");
  render(<ButtonTone />);
  expect(screen.getByRole("radiogroup", { name: "主按钮配色" })).toBeTruthy();
  fireEvent.click(color("哑光陶棕"));
  expect(header.getAttribute("data-tone")).toBe("clay");
  expect(JSON.stringify(w)).toBe(before);
  first.unmount();
  render(<Example />);
  const exampleHeader = screen.getByRole("banner");
  expect(within(exampleHeader).queryByRole("radiogroup")).toBeNull();
  expect(within(exampleHeader).queryByRole("combobox")).toBeNull();
  expect(exampleHeader.getAttribute("data-tone")).toBe("clay");
  expect(color("哑光陶棕").checked).toBe(true);
  fireEvent.change(mobile(), { target: { value: "ink" } });
  expect(exampleHeader.getAttribute("data-tone")).toBe("ink");
  expect(localStorage.getItem("youju:last")).toBe(last);
  expect(call).not.toHaveBeenCalled();
});

it("同源其他标签页的修改和移除能同步", () => {
  render(<ButtonTone />);
  localStorage.setItem(key, "clay");
  fireEvent(window, new StorageEvent("storage", { key, newValue: "clay" }));
  expect(color("哑光陶棕").checked).toBe(true);
  localStorage.removeItem(key);
  fireEvent(window, new StorageEvent("storage", { key, newValue: null }));
  expect(color("深墨黑").checked).toBe(true);
});

it("浏览器禁止存储时，切换仍适用于当前标签页，换批重建页头也保留", () => {
  const blocked = () => {
    throw new DOMException("blocked", "SecurityError");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
  const first = render(<ButtonTone />);
  expect(color("深墨黑").checked).toBe(true);
  fireEvent.click(color("哑光陶棕"));
  expect(mobile().value).toBe("clay");
  first.unmount();
  render(<ButtonTone />);
  expect(color("哑光陶棕").checked).toBe(true);
  fireEvent.click(color("深墨黑"));
  expect(mobile().value).toBe("ink");
});
