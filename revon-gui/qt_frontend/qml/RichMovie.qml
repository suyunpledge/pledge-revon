import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia

ColumnLayout {
    id: media
    required property url localFile
    required property var material
    function stamp(ms) {
        const n=Math.floor(Math.max(0,ms)/1000)
        return Math.floor(n/60)+":"+String(n%60).padStart(2,"0")
    }
    MediaPlayer {
        id: player;objectName: "richMoviePlayer"
        source: media.localFile;videoOutput:screen
        audioOutput: AudioOutput { id: sound }
    }
    Rectangle {
        Layout.fillWidth:true;Layout.fillHeight:true;radius:12;color:"#0b121e"
        VideoOutput {id:screen;anchors.fill:parent;fillMode:VideoOutput.PreserveAspectFit}
        Text {anchors.centerIn:parent;color:Theme.textSecondary;textFormat:Text.PlainText
              text:player.errorString||(player.hasVideo?"":player.hasAudio?"音频播放":"正在读取媒体…")}
        TapHandler {onTapped:player.playing?player.pause():player.play()}
    }
    RowLayout {
        Layout.fillWidth:true
        GlassButton {material:media.material;objectName:"richMoviePlay";text:player.playing?"暂停":"播放";enabled:!player.errorString
                     onClicked:player.playing?player.pause():player.play()}
        Text {color:Theme.textBody;text:media.stamp(player.position);font.pixelSize:12}
        Slider {Layout.fillWidth:true;from:0;to:Math.max(1,player.duration);value:player.position;enabled:player.seekable
                onMoved:player.position=Math.round(value); Accessible.name:"播放进度"}
        Text {color:Theme.textBody;text:media.stamp(player.duration);font.pixelSize:12}
        GlassButton {material:media.material;quiet:true;text:player.playbackRate+"×";onClicked:player.playbackRate=player.playbackRate>=2 ? 0.5 : player.playbackRate+0.25}
        GlassButton {material:media.material;quiet:true;text:sound.muted?"取消静音":"静音";onClicked:sound.muted=!sound.muted}
    }
    Component.onDestruction:player.stop()
}
