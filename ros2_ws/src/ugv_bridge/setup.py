from setuptools import setup
from glob import glob
setup(name="ugv_bridge", version="0.2.0",
    packages=["ugv_bridge"] if "ugv_bridge" == "ugv_bridge" else [],
    data_files=[("share/ament_index/resource_index/packages", ["resource/ugv_bridge"]),
                ("share/ugv_bridge", ["package.xml"])] +
               [(f"share/ugv_bridge/{d}", glob(f"{d}/*")) for d in ['config']],
    install_requires=["setuptools"], zip_safe=True,
    maintainer="Wojtek", maintainer_email="wojtek@example.invalid",
    description="ugv_bridge", license="MIT",
    entry_points={"console_scripts": ["ugv_bridge = ugv_bridge.ugv_bridge:main"]},
)
