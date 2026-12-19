from setuptools import setup
from glob import glob
setup(name="ugv_bringup", version="0.2.0",
    packages=["ugv_bringup"] if "ugv_bringup" == "ugv_bridge" else [],
    data_files=[("share/ament_index/resource_index/packages", ["resource/ugv_bringup"]),
                ("share/ugv_bringup", ["package.xml"])] +
               [(f"share/ugv_bringup/{d}", glob(f"{d}/*")) for d in ['launch', 'config', 'systemd']],
    install_requires=["setuptools"], zip_safe=True,
    maintainer="Wojtek", maintainer_email="wojtek@example.invalid",
    description="ugv_bringup", license="MIT",
)
