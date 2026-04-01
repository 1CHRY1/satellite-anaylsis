#!python.exe
# Much of this file borrowed from conda/core/portability.py:
#
# https://github.com/conda/conda/blob/master/conda/core/portability.py
#
# The license of which has been provided below:
#
# -----------------------------------------------------------------------------
#
# BSD 3-Clause License
#
# Copyright (c) 2012, Continuum Analytics, Inc.
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
#     * Redistributions of source code must retain the above copyright
#       notice, this list of conditions and the following disclaimer.
#     * Redistributions in binary form must reproduce the above copyright
#       notice, this list of conditions and the following disclaimer in the
#       documentation and/or other materials provided with the distribution.
#     * Neither the name of the copyright holder nor the names of its
#       contributors may be used to endorse or promote products
#       derived from this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

import platform
import re
import struct
import subprocess
import sys

on_win = sys.platform == 'win32'

# three capture groups: whole_shebang, executable, options
SHEBANG_REGEX = (
        # pretty much the whole match string
        br'^(#!'
        # allow spaces between #! and beginning of the executable path
        br'(?:[ ]*)'
        # the executable is the next text block without an escaped
        # space or non-space whitespace character
        br'(/(?:\\ |[^ \n\r\t])*)'
        # the rest of the line can contain option flags
        br'(.*)'
        # end whole_shebang group
        br')$')


def update_prefix(path, new_prefix, placeholder, mode='text'):
    if on_win and mode == 'text':
        # force all prefix replacements to forward slashes to simplify need to
        # escape backslashes replace with unix-style path separators
        new_prefix = new_prefix.replace('\\', '/')

    file_changed = False
    with open(path, 'rb+') as fh:
        original_data = fh.read()
        fh.seek(0)

        data = replace_prefix(original_data, mode, placeholder, new_prefix)

        # If the before and after content is the same, skip writing
        if data != original_data:
            fh.write(data)
            fh.truncate()
            file_changed = True

    if file_changed and platform.system() == "Darwin" and platform.machine() == "arm64":
        subprocess.run(
            ["/usr/bin/codesign", "-s", "-", "-f", path], capture_output=True
        )


def replace_prefix(data, mode, placeholder, new_prefix):
    if mode == 'text':
        data2 = text_replace(data, placeholder, new_prefix)
    elif mode == 'binary':
        data2 = binary_replace(data,
                               placeholder.encode('utf-8'),
                               new_prefix.encode('utf-8'))
        if not on_win and len(data2) != len(data):
            message = ("Found mismatched data length in binary file:\n"
                       "original data length: {len_orig!d})\n"
                       "new data length: {len_new!d}\n"
                       ).format(len_orig=len(data),
                                len_new=len(data2))
            raise ValueError(message)
    else:
        raise ValueError("Invalid mode: %r" % mode)
    return data2


def text_replace(data, placeholder, new_prefix):
    return data.replace(placeholder.encode('utf-8'), new_prefix.encode('utf-8'))


if on_win:
    def binary_replace(data, placeholder, new_prefix):
        new_prefix = new_prefix.lower()
        if placeholder in data:
            return replace_pyzzer_entry_point_shebang(data, placeholder, new_prefix)
        elif placeholder.lower() in data:
            return replace_pyzzer_entry_point_shebang(data, placeholder.lower(), new_prefix)
        return data

else:
    def binary_replace(data, placeholder, new_prefix):
        """Perform a binary replacement of `data`, where ``placeholder`` is
        replaced with ``new_prefix`` and the remaining string is padded with null
        characters.  All input arguments are expected to be bytes objects."""

        def replace(match):
            occurances = match.group().count(placeholder)
            padding = (len(placeholder) - len(new_prefix)) * occurances
            if padding < 0:
                raise ValueError("negative padding")
            return match.group().replace(placeholder, new_prefix) + b'\0' * padding

        pat = re.compile(re.escape(placeholder) + b'([^\0]*?)\0')
        return pat.sub(replace, data)


def replace_pyzzer_entry_point_shebang(all_data, placeholder, new_prefix):
    """Code adapted from pyzzer. This is meant to deal with entry point exe's
    created by distlib, which consist of a launcher, then a shebang, then a zip
    archive of the entry point code to run.  We need to change the shebang.
    """
    # Copyright (c) 2013 Vinay Sajip.
    #
    # Permission is hereby granted, free of charge, to any person obtaining a copy
    # of this software and associated documentation files (the "Software"), to deal
    # in the Software without restriction, including without limitation the rights
    # to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    # copies of the Software, and to permit persons to whom the Software is
    # furnished to do so, subject to the following conditions:
    #
    # The above copyright notice and this permission notice shall be included in
    # all copies or substantial portions of the Software.
    #
    # THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    # IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    # FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    # AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    # LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    # OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
    # THE SOFTWARE.
    launcher = shebang = None
    pos = all_data.rfind(b'PK\x05\x06')
    if pos >= 0:
        end_cdr = all_data[pos + 12:pos + 20]
        cdr_size, cdr_offset = struct.unpack('<LL', end_cdr)
        arc_pos = pos - cdr_size - cdr_offset
        data = all_data[arc_pos:]
        if arc_pos > 0:
            pos = all_data.rfind(b'#!', 0, arc_pos)
            if pos >= 0:
                shebang = all_data[pos:arc_pos]
                if pos > 0:
                    launcher = all_data[:pos]

        if data and shebang and launcher:
            if hasattr(placeholder, 'encode'):
                placeholder = placeholder.encode('utf-8')
            if hasattr(new_prefix, 'encode'):
                new_prefix = new_prefix.encode('utf-8')
            shebang = shebang.replace(placeholder, new_prefix)
            all_data = b"".join([launcher, shebang, data])
    return all_data


_prefix_records = [
('DLLs/_tkinter.pyd', 'C:\\miniconda3\\conda-bld\\python-split_1762209158160\\_h_env', 'binary'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal2tiles.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal2xyz.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_calc.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_edit.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_fillnodata.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_merge.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_pansharpen.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_polygonize.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_proximity.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_retile.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdal_sieve.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdalattachpct.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdalcompare.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/gdalmove.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/ogr_layer_algebra.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/ogrmerge.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/pct2rgb.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/GDAL-3.6.2-py3.9-win-amd64.egg-info/scripts/rgb2pct.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Lib/site-packages/numpy/__config__.py', 'D:/bld/numpy_1707225561314/_h_env', 'text'),
('Lib/site-packages/scipy/__config__.py', 'C:/bld/scipy-split_1716470385682/_h_env', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\AUTHORS.txt', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\INSTALLER', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\LICENSE.txt', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\METADATA', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\RECORD', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\REQUESTED', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\WHEEL', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\entry_points.txt', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile-1.2.1.dist-info\\top_level.txt', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile\\__init__.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile\\__pycache__\\__init__.cpython-39.pyc', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Lib\\site-packages\\mercantile\\scripts\\__init__.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Lib\\site-packages\\mercantile\\scripts\\__pycache__\\__init__.cpython-39.pyc', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Library/WebP/cmake/WebPTargets.cmake', 'D:/bld/libwebp-base_1752159304429/_h_env', 'text'),
('Library/bin/c_rehash.pl', 'D:\\\\bld\\\\openssl_split_1769554854877\\\\_h_env', 'text'),
('Library/bin/gdal-config', 'D:/bld/gdal-split_1678751943097/_h_env', 'text'),
('Library/bin/kea-config.bat', 'D:/bld/kealib_1669245759018/_h_env', 'text'),
('Library/bin/nc-config', 'D:/bld/libnetcdf_1678308527783/_h_env', 'text'),
('Library/bin/pcre2-config', 'D:/bld/pcre2-split-recipe_1665562852144/_h_env', 'text'),
('Library/bin/tcl86t.dll', 'C:\\b\\abs_933obpeb5t\\croot\\tk_1755243793210\\_h_env', 'binary'),
('Library/cmake/hdf4/hdf4-targets.cmake', 'D:\\\\bld\\\\hdf4_1678292541879\\\\_h_env', 'text'),
('Library/cmake/hdf5-targets.cmake', 'D:/bld/hdf5_split_1671624031008/_h_env', 'text'),
('Library/etc/fonts/conf.d/README', 'D:/bld/fontconfig_1771382559288/_h_env', 'text'),
('Library/include/cpl_config.h', 'D:/bld/gdal-split_1678751943097/_h_env', 'text'),
('Library/lib/cmake/boost_atomic-1.78.0/boost_atomic-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_chrono-1.78.0/boost_chrono-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_container-1.78.0/boost_container-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_context-1.78.0/boost_context-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_contract-1.78.0/boost_contract-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_coroutine-1.78.0/boost_coroutine-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_date_time-1.78.0/boost_date_time-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_exception-1.78.0/boost_exception-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_fiber-1.78.0/boost_fiber-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_filesystem-1.78.0/boost_filesystem-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_graph-1.78.0/boost_graph-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_graph_parallel-1.78.0/boost_graph_parallel-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_headers-1.78.0/boost_headers-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_iostreams-1.78.0/boost_iostreams-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_json-1.78.0/boost_json-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_locale-1.78.0/boost_locale-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_log-1.78.0/boost_log-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_log_setup-1.78.0/boost_log_setup-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_math_c99-1.78.0/boost_math_c99-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_math_c99f-1.78.0/boost_math_c99f-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_math_c99l-1.78.0/boost_math_c99l-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_math_tr1-1.78.0/boost_math_tr1-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_math_tr1f-1.78.0/boost_math_tr1f-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_math_tr1l-1.78.0/boost_math_tr1l-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_mpi-1.78.0/boost_mpi-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_nowide-1.78.0/boost_nowide-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_prg_exec_monitor-1.78.0/boost_prg_exec_monitor-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_program_options-1.78.0/boost_program_options-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_random-1.78.0/boost_random-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_regex-1.78.0/boost_regex-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_serialization-1.78.0/boost_serialization-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_stacktrace_noop-1.78.0/boost_stacktrace_noop-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_stacktrace_windbg-1.78.0/boost_stacktrace_windbg-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_stacktrace_windbg_cached-1.78.0/boost_stacktrace_windbg_cached-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_system-1.78.0/boost_system-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_test_exec_monitor-1.78.0/boost_test_exec_monitor-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_thread-1.78.0/boost_thread-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_timer-1.78.0/boost_timer-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_type_erasure-1.78.0/boost_type_erasure-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_unit_test_framework-1.78.0/boost_unit_test_framework-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_wave-1.78.0/boost_wave-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/boost_wserialization-1.78.0/boost_wserialization-config.cmake', 'D:/bld/boost-cpp_1692974833211/_h_env', 'text'),
('Library/lib/cmake/libdeflate/libdeflate-targets.cmake', 'D:/bld/libdeflate_1673785945037/_h_env', 'text'),
('Library/lib/cmake/netCDF/netCDFTargets.cmake', 'D:/bld/libnetcdf_1678308527783/_h_env', 'text'),
('Library/lib/libhdf4.settings', 'D:/bld/hdf4_1678292541879/_h_env', 'text'),
('Library/lib/libhdf5.settings', 'D:/bld/hdf5_split_1671624031008/_h_env', 'text'),
('Library/lib/libnetcdf.settings', 'D:/bld/libnetcdf_1678308527783/_h_env', 'text'),
('Library/lib/openjpeg-2.5/OpenJPEGConfig.cmake', 'D:/bld/openjpeg_1671435283899/_h_env', 'text'),
('Library/lib/pkgconfig/Lerc.pc', 'C:/bld/lerc_1773113195638/_h_env', 'text'),
('Library/lib/pkgconfig/blas.pc', 'D:/bld/blas-split_1763439755116/_h_env', 'text'),
('Library/lib/pkgconfig/blosc.pc', 'D:/bld/blosc_1719266010712/_h_env', 'text'),
('Library/lib/pkgconfig/cairo-ft.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cairo-gobject.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cairo-pdf.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cairo-png.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cairo-ps.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cairo-svg.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cairo-win32.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cairo.pc', 'D:\\bld\\cairo_1660342399633\\_h_env', 'text'),
('Library/lib/pkgconfig/cblas.pc', 'D:/bld/blas-split_1763439755116/_h_env', 'text'),
('Library/lib/pkgconfig/cfitsio.pc', 'D:/bld/cfitsio_1668757061799/_h_env', 'text'),
('Library/lib/pkgconfig/fontconfig.pc', 'D:/bld/fontconfig_1771382559288/_h_env', 'text'),
('Library/lib/pkgconfig/freetype2.pc', 'D:/bld/freetype-split_1772755786669/_h_env', 'text'),
('Library/lib/pkgconfig/gdal.pc', 'D:/bld/gdal-split_1678751943097/_h_env', 'text'),
('Library/lib/pkgconfig/hdf-4.2.15.pc', 'D:/bld/hdf4_1678292541879/_h_env', 'text'),
('Library/lib/pkgconfig/hdf5.pc', 'D:/bld/hdf5_split_1671624031008/_h_env', 'text'),
('Library/lib/pkgconfig/hdf5_cpp.pc', 'D:/bld/hdf5_split_1671624031008/_h_env', 'text'),
('Library/lib/pkgconfig/hdf5_hl.pc', 'D:/bld/hdf5_split_1671624031008/_h_env', 'text'),
('Library/lib/pkgconfig/hdf5_hl_cpp.pc', 'D:/bld/hdf5_split_1671624031008/_h_env', 'text'),
('Library/lib/pkgconfig/lapack.pc', 'D:/bld/blas-split_1763439755116/_h_env', 'text'),
('Library/lib/pkgconfig/libcrypto.pc', 'D:/bld/openssl_split_1769554854877/_h_env', 'text'),
('Library/lib/pkgconfig/libcurl.pc', 'D:/bld/curl_split_recipe_1773218176661/_h_env', 'text'),
('Library/lib/pkgconfig/libdeflate.pc', 'D:/bld/libdeflate_1673785945037/_h_env', 'text'),
('Library/lib/pkgconfig/libjpeg.pc', 'D:/bld/libjpeg-turbo_1694566335720/_h_env', 'text'),
('Library/lib/pkgconfig/liblzma.pc', 'C:/Users/task_177254811485296/croot/xz_1772548373874/_h_env', 'text'),
('Library/lib/pkgconfig/libpcre2-16.pc', 'D:/bld/pcre2-split-recipe_1665562852144/_h_env', 'text'),
('Library/lib/pkgconfig/libpcre2-32.pc', 'D:/bld/pcre2-split-recipe_1665562852144/_h_env', 'text'),
('Library/lib/pkgconfig/libpcre2-8.pc', 'D:/bld/pcre2-split-recipe_1665562852144/_h_env', 'text'),
('Library/lib/pkgconfig/libpcre2-posix.pc', 'D:/bld/pcre2-split-recipe_1665562852144/_h_env', 'text'),
('Library/lib/pkgconfig/libpng.pc', 'D:/bld/bld/rattler-build_libpng_1770691504/h_env', 'text'),
('Library/lib/pkgconfig/libpng16.pc', 'D:/bld/bld/rattler-build_libpng_1770691504/h_env', 'text'),
('Library/lib/pkgconfig/libsharpyuv.pc', 'D:/bld/libwebp-base_1752159304429/_h_env', 'text'),
('Library/lib/pkgconfig/libssh2.pc', 'D:/bld/libssh2-split_1745608374449/_h_env', 'text'),
('Library/lib/pkgconfig/libssl.pc', 'D:/bld/openssl_split_1769554854877/_h_env', 'text'),
('Library/lib/pkgconfig/libtiff-4.pc', 'D:/bld/libtiff_1678204329767/_h_env', 'text'),
('Library/lib/pkgconfig/libturbojpeg.pc', 'D:/bld/libjpeg-turbo_1694566335720/_h_env', 'text'),
('Library/lib/pkgconfig/libwebp.pc', 'D:/bld/libwebp-base_1752159304429/_h_env', 'text'),
('Library/lib/pkgconfig/libwebpdecoder.pc', 'D:/bld/libwebp-base_1752159304429/_h_env', 'text'),
('Library/lib/pkgconfig/libwebpdemux.pc', 'D:/bld/libwebp-base_1752159304429/_h_env', 'text'),
('Library/lib/pkgconfig/libwebpmux.pc', 'D:/bld/libwebp-base_1752159304429/_h_env', 'text'),
('Library/lib/pkgconfig/libxml-2.0.pc', 'D:/bld/libxml2_1761765856819/_h_env', 'text'),
('Library/lib/pkgconfig/libzip.pc', 'D:/bld/libzip_1730441985570/_h_env', 'text'),
('Library/lib/pkgconfig/libzstd.pc', 'D:/bld/bld/rattler-build_zstd_1764777142/h_env', 'text'),
('Library/lib/pkgconfig/netcdf.pc', 'D:/bld/libnetcdf_1678308527783/_h_env', 'text'),
('Library/lib/pkgconfig/openssl.pc', 'D:/bld/openssl_split_1769554854877/_h_env', 'text'),
('Library/lib/pkgconfig/pixman-1.pc', 'D:/bld/bld/rattler-build_pixman_1754665193/h_env', 'text'),
('Library/lib/pkgconfig/poppler-cpp.pc', 'D:/bld/poppler-split_1678653606221/_h_env', 'text'),
('Library/lib/pkgconfig/poppler-glib.pc', 'D:/bld/poppler-split_1678653606221/_h_env', 'text'),
('Library/lib/pkgconfig/poppler.pc', 'D:/bld/poppler-split_1678653606221/_h_env', 'text'),
('Library/lib/pkgconfig/proj.pc', 'D:/bld/proj_1673950540172/_h_env', 'text'),
('Library/lib/pkgconfig/tiledb.pc', 'D:/bld/tiledb_1673635429016/_h_env', 'text'),
('Library/lib/pkgconfig/xerces-c.pc', 'D:/bld/xerces-c_1727733449915/_h_env', 'text'),
('Library/lib/pkgconfig/zlib.pc', 'C:/b/abs_32dad41tdx/croot/zlib-split_1756475910568/_h_env', 'text'),
('Library/lib/tclConfig.sh', 'C:\\b\\abs_933obpeb5t\\croot\\tk_1755243793210\\_h_env', 'text'),
('Scripts/conda-pack-script.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Scripts/conda-pack.exe', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Scripts/gdal2tiles.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal2xyz.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_calc.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_edit.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_fillnodata.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_merge.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_pansharpen.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_polygonize.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_proximity.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_retile.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdal_sieve.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdalattachpct.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdalcompare.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/gdalmove.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/httpx-script.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Scripts/httpx.exe', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Scripts/morecantile-script.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Scripts/morecantile.exe', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Scripts/normalizer-script.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Scripts/normalizer.exe', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Scripts/ogr_layer_algebra.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/ogrmerge.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/pct2rgb.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts/pip-script.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Scripts/pip.exe', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Scripts/pip3-script.py', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('Scripts/pip3.exe', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('Scripts/rgb2pct.py', 'D:\\bld\\gdal-split_1678751943097\\_h_env', 'text'),
('Scripts\\mercantile.exe', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'binary'),
('etc\\aau_token', 'D:\\Users\\jackstark\\miniconda3\\envs\\satellite-agent', 'text'),
('python.pdb', 'C:\\miniconda3\\conda-bld\\python-split_1762209158160\\_h_env', 'binary'),
('python39.pdb', 'C:\\miniconda3\\conda-bld\\python-split_1762209158160\\_h_env', 'binary'),
('pythonw.pdb', 'C:\\miniconda3\\conda-bld\\python-split_1762209158160\\_h_env', 'binary'),
('share/pkgconfig/poppler-data.pc', '/home/conda/feedstock_root/build_artifacts/poppler-data_1675353549359/_h_env_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehold_placehol', 'text')
]

if __name__ == '__main__':
    import os
    import argparse
    parser = argparse.ArgumentParser(
            prog='conda-unpack',
            description=('Finish unpacking the environment after unarchiving. '
                         'Cleans up absolute prefixes in any remaining files'))
    parser.add_argument('--version',
                        action='store_true',
                        help='Show version then exit')
    args = parser.parse_args()
    # Manually handle version printing to output to stdout in python < 3.4
    if args.version:
        print('conda-unpack 0.8.1')
    else:
        script_dir = os.path.dirname(__file__)
        new_prefix = os.path.abspath(os.path.dirname(script_dir))
        for path, placeholder, mode in _prefix_records:
            new_path = os.path.join(new_prefix, path)
            if on_win:
                new_path = new_path.replace('\\', '/')
            update_prefix(new_path, new_prefix, placeholder, mode=mode)
