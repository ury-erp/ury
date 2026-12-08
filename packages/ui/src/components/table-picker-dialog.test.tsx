import { describe, expect, it } from "vitest"
import { render, screen, within } from "@testing-library/react"
import { TablePickerDialog, type PickerTableOption } from "./table-picker-dialog"

const labels = {
  title: "Transfer table",
  description: "Pick a destination table",
  currentLabel: "Current table",
  searchPlaceholder: "Search tables",
  empty: "No tables",
  cancel: "Cancel",
  confirm: "Transfer",
  loading: "Loading",
}

function renderDialog(options: PickerTableOption[]) {
  render(
    <TablePickerDialog
      open
      onOpenChange={() => {}}
      sourceName="T1"
      options={options}
      labels={labels}
      onConfirm={() => {}}
    />
  )
  return screen.getByRole("dialog")
}

describe("TablePickerDialog", () => {
  it("orders rooms and tables naturally (T1 < T2 < T10)", () => {
    const dialog = renderDialog([
      { name: "T10", room: "Room2" },
      { name: "Takeaway10", room: "Takeaway" },
      { name: "T2", room: "Room10" },
      { name: "Takeaway2", room: "Takeaway" },
      { name: "T1", room: "Room2" },
      { name: "T1B10", room: "Room2" },
      { name: "T1B2", room: "Room2" },
    ])

    const roomHeaders = within(dialog)
      .getAllByText(/^(Room|Takeaway)/, { selector: "p.text-xs" })
      .map((el) => el.textContent)
    expect(roomHeaders).toEqual(["Room2", "Room10", "Takeaway"])

    // Table name paragraphs are the only `p.font-medium` nodes, so their DOM
    // order is the rendered order.
    const namesInOrder = Array.from(dialog.querySelectorAll("p.font-medium")).map(
      (el) => el.textContent
    )
    // Sorted room-major, then by name within each room.
    expect(namesInOrder).toEqual([
      "T1",
      "T1B2",
      "T1B10",
      "T10",
      "T2",
      "Takeaway2",
      "Takeaway10",
    ])
  })

  it("ignores letter case for ordering and keeps exact-room groups separate", () => {
    const dialog = renderDialog([
      { name: "table3", room: "room1" },
      { name: "Table10", room: "Room1" },
      { name: "table2", room: "Room1" },
    ])

    // Rooms group by exact string, so "Room1" and "room1" stay separate;
    // the collator ties on case and the code-unit tie-break puts "Room1"
    // first, deterministically.
    const roomHeaders = within(dialog)
      .getAllByText(/^room1$/i, { selector: "p.text-xs" })
      .map((el) => el.textContent)
    expect(roomHeaders).toEqual(["Room1", "room1"])

    // "table2" < "Table10" only when case is ignored and digits compare
    // numerically; a plain localeCompare would put "Table10" first.
    const namesInOrder = Array.from(dialog.querySelectorAll("p.font-medium")).map(
      (el) => el.textContent
    )
    expect(namesInOrder).toEqual(["table2", "Table10", "table3"])
  })
})
