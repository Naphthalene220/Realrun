// Refresh macOS Classic Bluetooth service records without opening a location session.
#import <Foundation/Foundation.h>
#import <IOBluetooth/IOBluetooth.h>

@interface ServiceQuery : NSObject
@property(atomic) BOOL done;
@end

@implementation ServiceQuery
- (void)sdpQueryComplete:(IOBluetoothDevice *)device status:(IOReturn)status {
    self.done = YES;
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2) {
            fprintf(stderr, "用法：refresh-iap2 '已配对的 iPhone 名称'\n");
            return 2;
        }
        NSString *name = [NSString stringWithUTF8String:argv[1]];
        IOBluetoothDevice *phone = nil;
        for (IOBluetoothDevice *device in [IOBluetoothDevice pairedDevices]) {
            if (![device.name isEqualToString:name]) continue;
            if (phone) {
                fprintf(stderr, "发现同名设备，请先区分设备名称。\n");
                return 2;
            }
            phone = device;
        }
        if (!phone) {
            fprintf(stderr, "未找到已配对设备，请检查名称和蓝牙权限。\n");
            return 1;
        }
        uuid_t bytes;
        [[[NSUUID alloc] initWithUUIDString:@"00000000-deca-fade-deca-deafdecacafe"] getUUIDBytes:bytes];
        IOBluetoothSDPUUID *uuid = [IOBluetoothSDPUUID uuidWithBytes:bytes length:16];
        if (![phone getServiceRecordForUUID:uuid]) {
            ServiceQuery *query = [ServiceQuery new];
            IOReturn status = [phone performSDPQuery:query];
            if (status != kIOReturnSuccess) {
                fprintf(stderr, "无法启动 SDP 查询 (0x%x)\n", status);
                return 1;
            }
            // Records may populate even when macOS does not deliver the callback.
            NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:18];
            while (!query.done && deadline.timeIntervalSinceNow > 0) {
                [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
            }
        }
        if (![phone getServiceRecordForUUID:uuid]) {
            fprintf(stderr, "仍未发现 iAP2 服务记录。\n");
            return 1;
        }
        puts("已找到 iAP2 服务记录，请在控制台移除失败会话并重新连接。");
        return 0;
    }
}
