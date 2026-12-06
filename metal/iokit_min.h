/* The IOKit calls msm_gpu.c makes: the public iPhoneOS SDK has the framework but no headers. */
#pragma once
#include <mach/mach.h>
#include <CoreFoundation/CoreFoundation.h>
typedef mach_port_t io_object_t;
typedef io_object_t io_service_t;
typedef io_object_t io_connect_t;
#define kIOMainPortDefault   MACH_PORT_NULL
#define kIOMapAnywhere       0x00000001
#define kIOReturnSuccess     0
#define kIOReturnNoMemory    ((kern_return_t)0xe00002bd)
#define kIOReturnBadArgument ((kern_return_t)0xe00002c2)
#define kIOReturnUnsupported ((kern_return_t)0xe00002c7)
#define kIOReturnBusy        ((kern_return_t)0xe00002d5)
#define kIOReturnTimeout     ((kern_return_t)0xe00002d6)
#define kIOReturnNotReady    ((kern_return_t)0xe00002d8)
CFMutableDictionaryRef IOServiceMatching(const char *name);
io_service_t IOServiceGetMatchingService(mach_port_t port, CFDictionaryRef matching);
kern_return_t IOServiceOpen(io_service_t service, task_port_t owning, uint32_t type, io_connect_t *connect);
kern_return_t IOServiceClose(io_connect_t connect);
kern_return_t IOObjectRelease(io_object_t object);
kern_return_t IOConnectCallStructMethod(mach_port_t c, uint32_t sel, const void *in, size_t insz, void *out, size_t *outsz);
kern_return_t IOConnectCallScalarMethod(mach_port_t c, uint32_t sel, const uint64_t *in, uint32_t n, uint64_t *out, uint32_t *nout);
kern_return_t IOConnectMapMemory64(io_connect_t c, uint32_t type, task_port_t task, mach_vm_address_t *addr, mach_vm_size_t *size, uint32_t options);
kern_return_t IOConnectUnmapMemory64(io_connect_t c, uint32_t type, task_port_t task, mach_vm_address_t addr);
