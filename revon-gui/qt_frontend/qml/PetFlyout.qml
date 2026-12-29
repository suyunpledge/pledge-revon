import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Controls.FluentWinUI3 as WinUI

WinUI.Menu {
    id: flyout
    property string symbol: ""
    property bool offered: true
    property string itemId: ""
    property int heightLimit: 382
    function rowsHeight() {
        // ListView.contentHeight can lag the submenu delegates on first open.
        let total = topPadding + bottomPadding
        for (let i=0; i<count; ++i) {
            const row = itemAt(i)
            if (row) total += row.height
        }
        return total
    }
    implicitHeight: Math.min(heightLimit, rowsHeight())
    popupType: Controls.Popup.Window
    required property var owner
    onOpened: {
        const win = contentItem.Window.window
        if (!itemId || !owner || !win || !parent || win===parent.Window.window) return
        // Qt may fit only the content and ignore the WinUI shadow insets.
        // Use the launcher screen even when another monitor touches its edge.
        const anchor = parent.mapToGlobal(parent.width / 2, parent.height / 2)
        const area = owner.pets.workArea(Math.round(anchor.x), Math.round(anchor.y))
        const px = Math.max(area.left+1, Math.min(win.x,area.right-win.width-1))
        const py = Math.max(area.top+1, Math.min(win.y,area.bottom-win.height-1))
        if (win.x!==px) win.x=px
        if (win.y!==py) win.y=py
    }
    cascade: true
    width: 210
    font.family: "Microsoft YaHei UI"
    font.pixelSize: 14
    enter: null
    exit: null

    // A Menu's visible property controls its popup window. Only toggle its
    // launcher here; opening a parent must never open all the children.
    delegate: PetCommand {
        objectName: subMenu ? subMenu.itemId : ""
        offered: !subMenu || subMenu.offered
        symbol: subMenu ? subMenu.symbol : ""
    }
    contentItem: ListView {
        implicitHeight: contentHeight
        model: flyout.contentModel
        currentIndex: flyout.currentIndex
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        WinUI.ScrollIndicator.vertical: WinUI.ScrollIndicator {}
        Shortcut {
            sequence: "Alt+F4"
            context: Qt.WindowShortcut
            enabled: flyout.visible
            onActivated: flyout.owner.closeCompanion()
        }
    }
}
