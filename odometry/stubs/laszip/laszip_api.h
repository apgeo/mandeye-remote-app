// Stands in for LASzip: the live odometry reads and writes no point files, but HDMapping's sources mention them.
// Every call fails.
#pragma once

using laszip_POINTER = void*;
using laszip_BOOL = int;
using laszip_U8 = unsigned char;
using laszip_U16 = unsigned short;
using laszip_I16 = short;
using laszip_U32 = unsigned int;
using laszip_I32 = int;
using laszip_I64 = long long;
using laszip_U64 = unsigned long long;
using laszip_F64 = double;
using laszip_CHAR = char;

struct laszip_geokey_struct
{
    laszip_U16 key_id, tiff_tag_location, count, value_offset;
};

struct laszip_vlr_struct
{
    laszip_U16 reserved;
    laszip_CHAR user_id[16];
    laszip_U16 record_id, record_length_after_header;
    laszip_CHAR description[32];
    laszip_U8* data;
};

struct laszip_header
{
    laszip_U16 file_source_ID, global_encoding;
    laszip_U8 version_major, version_minor, point_data_format;
    laszip_U16 header_size, point_data_record_length;
    laszip_U32 offset_to_point_data, number_of_variable_length_records, number_of_point_records;
    laszip_U32 number_of_points_by_return[5];
    laszip_F64 x_scale_factor, y_scale_factor, z_scale_factor, x_offset, y_offset, z_offset;
    laszip_F64 max_x, min_x, max_y, min_y, max_z, min_z;
    laszip_U64 extended_number_of_point_records, extended_number_of_points_by_return[15];
    laszip_vlr_struct* vlrs;
};

struct laszip_point
{
    laszip_I32 X, Y, Z;
    laszip_U16 intensity;
    laszip_U8 return_number, number_of_returns, classification, user_data;
    laszip_U16 point_source_ID;
    laszip_F64 gps_time;
    laszip_U16 rgb[4];
    laszip_I32 num_extra_bytes;
    laszip_U8* extra_bytes;
};

inline int laszip_create(laszip_POINTER*) { return 1; }
inline int laszip_destroy(laszip_POINTER) { return 1; }
inline int laszip_open_reader(laszip_POINTER, const char*, laszip_BOOL*) { return 1; }
inline int laszip_close_reader(laszip_POINTER) { return 1; }
inline int laszip_open_writer(laszip_POINTER, const char*, laszip_BOOL) { return 1; }
inline int laszip_close_writer(laszip_POINTER) { return 1; }
inline int laszip_get_header_pointer(laszip_POINTER, laszip_header**) { return 1; }
inline int laszip_set_header(laszip_POINTER, const laszip_header*) { return 1; }
inline int laszip_get_point_pointer(laszip_POINTER, laszip_point**) { return 1; }
inline int laszip_get_point_count(laszip_POINTER, laszip_I64*) { return 1; }
inline int laszip_read_point(laszip_POINTER) { return 1; }
inline int laszip_write_point(laszip_POINTER) { return 1; }
inline int laszip_get_coordinates(laszip_POINTER, laszip_F64*) { return 1; }
inline int laszip_set_coordinates(laszip_POINTER, const laszip_F64*) { return 1; }
inline int laszip_set_geokeys(laszip_POINTER, laszip_U32, const laszip_geokey_struct*) { return 1; }
inline int laszip_update_inventory(laszip_POINTER) { return 1; }
