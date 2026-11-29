import QtQuick
import QtQuick.Controls
import QtMultimedia

Item {
    id: pane
    property url fileUrl
    MediaPlayer {
        id: player; objectName: "outputPreviewPlayer"; source: pane.fileUrl; videoOutput: screen
        audioOutput: AudioOutput {}
    }
    VideoOutput { id: screen; anchors { fill: parent; bottomMargin: 50 } }
    Row {
        anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter }
        Button { text: player.playbackState === MediaPlayer.PlayingState ? "暂停" : "播放"; onClicked: player.playbackState === MediaPlayer.PlayingState ? player.pause() : player.play() }
        Slider { width: Math.max(60, pane.width - 110); from: 0; to: Math.max(1, player.duration); value: player.position; enabled: player.seekable; onMoved: player.position = value }
    }
    Label { anchors.centerIn: parent; visible: !!player.errorString; text: player.errorString }
}
